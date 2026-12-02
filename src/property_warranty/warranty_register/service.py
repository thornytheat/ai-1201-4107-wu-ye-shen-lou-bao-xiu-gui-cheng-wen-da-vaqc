from dataclasses import replace

from ..building_rollout.adjudication import adjudicate_rollout, rollout_has_pair_tags
from ..contracts import Rejected, decode, encode, identifier, integer, object_value
from .contracts import WarrantyProvisionAmendment, clause_fingerprint
from .index_storage import (ChainDB, update_warranty_provision_records, load_clause_release,
                            load_clause_policy, latest_clause_release,
                            load_building_releases, apply_building_decisions)


def replay_command(db, key, clause_payload):
    clause_stored = db.execute('SELECT content,event FROM applied WHERE operation=?', (key,)).fetchone()
    if clause_stored is not None:
        if clause_stored[0] != clause_payload:
            raise Rejected('operation-id-in-use', 'The publication token cannot be reused for another command', 409)
        return decode(clause_stored[1])
    return None


def branch_clause_release(db, current_clause, parent, command, clause_token, metadata, rules):
    clause_release = current_clause + 1
    db.execute('INSERT INTO releases VALUES (?,?,?)', (clause_release, parent, encode(rules)))
    report = {'revision': clause_release, 'parent': parent, **metadata}
    db.execute('INSERT INTO applied VALUES (?,?,?)', (clause_token, command, encode(report)))
    return report


def check_clause_base(db, clause_observed):
    current_clause = latest_clause_release(db)
    if clause_observed != current_clause:
        raise Rejected('stale-base', f'Compare against publication {current_clause} before updating', 409)
    return current_clause


class WarrantyProvisionRegister:
    def __init__(self, path, clause_tokenizer, *, retire_warranty_provision_withdrawals=False, validate=None):
        self.chain = ChainDB(path)
        self.compile_terms = clause_tokenizer
        self.permanent = retire_warranty_provision_withdrawals
        self.validate = validate

    def current_clause(self):
        with self.chain.open_clause_transaction() as store:
            return latest_clause_release(store)

    def clause_snapshot(self, clause_edition_id=None):
        with self.chain.open_clause_transaction() as store:
            latest = latest_clause_release(store)
            clause_requested = latest if clause_edition_id is None else clause_edition_id
            return load_clause_release(store, clause_requested, latest)

    def publish(self, clause_request_body):
        clause_entry = WarrantyProvisionAmendment.from_body(clause_request_body)
        command = clause_fingerprint(['append-delta', clause_request_body])
        with self.chain.open_clause_transaction(append=True) as store:
            replayed = replay_command(store, clause_entry.operation_id, command)
            if replayed is not None:
                return replayed
            current_clause = check_clause_base(store, clause_entry.clause_version)
            for entity in clause_entry.upserts:
                if store.execute('SELECT blocked_at FROM blocked_objects WHERE object_key=?', (entity['id'],)).fetchone():
                    raise Rejected('record-revoked', 'The identifier was permanently withdrawn', 409)
            effective = load_clause_policy(store, current_clause) | clause_entry.clause_rules
            if self.validate is not None:
                self.validate(effective)
            rollout = None
            if clause_entry.rollout is not None or rollout_has_pair_tags(clause_entry.upserts):
                pointers = {building: row['release'] for building, row in load_building_releases(store).items()}
                rollout = adjudicate_rollout(
                    upserts=clause_entry.upserts, rollout=clause_entry.rollout,
                    coverage=effective.get('building_coverage', []),
                    pointers=pointers, base_release=current_clause,
                    new_release=current_clause + 1,
                    operation_id=clause_entry.operation_id)
            removed = clause_entry.withdrawals + clause_entry.revocations
            clause_blocked = removed if self.permanent else clause_entry.revocations
            metrics = {'upserted': len(clause_entry.upserts), 'withdrawn': len(clause_entry.withdrawals), 'retired': len(clause_blocked)}
            if rollout is not None:
                metrics['rollout'] = rollout.as_dict()
                metrics['building_releases'] = dict(sorted(rollout.building_releases.items()))
            clause_record = branch_clause_release(store, current_clause, current_clause, command, clause_entry.operation_id, metrics, effective)
            update_warranty_provision_records(store, clause_record['revision'], clause_entry.upserts, removed, clause_blocked, self.compile_terms)
            if rollout is not None:
                apply_building_decisions(store, rollout)
            return clause_record

    def building_rollout_status(self):
        with self.chain.open_clause_transaction() as store:
            head = latest_clause_release(store)
            pointers = load_building_releases(store)
            return {'release': head, 'building_releases': pointers,
                    'enabled_buildings': tuple(sorted(b for b, row in pointers.items() if row['state'] == 'enabled')),
                    'held_buildings': tuple(sorted(b for b, row in pointers.items() if row['state'] == 'held'))}

    def building_release_for(self, building):
        if not isinstance(building, str) or not building.strip():
            return None
        with self.chain.open_clause_transaction() as store:
            return load_building_releases(store).get(building.strip().casefold())

    def rollback(self, clause_request_body):
        transfer = object_value(clause_request_body, 'rollback')
        if transfer.keys() != {'base', 'operation_id', 'to'}:
            raise Rejected('invalid-rollback', 'Select a target revision and supply the source revision')
        clause_token = identifier(transfer['operation_id'], 'operation_id')
        clause_requested = integer(transfer['to'], 'to', 1)
        base = integer(transfer['base'], 'base')
        command = clause_fingerprint(['switch-ancestor', clause_request_body])
        with self.chain.open_clause_transaction(append=True) as store:
            already = replay_command(store, clause_token, command)
            if already is not None:
                return already
            clause_head = check_clause_base(store, base)
            if clause_requested >= clause_head:
                raise Rejected('invalid-rollback', 'A revision can only be restored from an earlier publication')
            return branch_clause_release(store, clause_head, clause_requested, command, clause_token, {'rollback_from': clause_head}, load_clause_policy(store, clause_requested))

    def decide(self, repair_incident_scope, clause_request_body, evaluate_clause):
        clause_payload = clause_fingerprint(clause_request_body)
        reader = repair_incident_scope.actor.owner_key
        with self.chain.open_clause_transaction(append=True) as store:
            clause_head = latest_clause_release(store)
            if not clause_head:
                raise Rejected('catalog-empty', 'No changes have been published yet', 503)
            clause_version = clause_head if repair_incident_scope.clause_edition_id is None else repair_incident_scope.clause_edition_id
            building_pointer = None
            if repair_incident_scope.clause_edition_id is None:
                building = resolve_query_building(repair_incident_scope.options,
                                                   load_clause_policy(store, clause_head))
                pointer = load_building_releases(store).get(building) if building else None
                if pointer is not None:
                    clause_version = pointer['release']
                    building_pointer = clause_version
                elif 'building_release' in repair_incident_scope.options:
                    clause_version = integer(repair_incident_scope.options['building_release'],
                                             'building_release', 1)
                    building_pointer = clause_version
            former = store.execute('SELECT principal,content,evaluated_head,statement FROM issued WHERE request=?',
                                   (repair_incident_scope.clause_token,)).fetchone()
            if former is not None:
                if former[:3] != (reader, clause_payload, clause_head):
                    raise Rejected('decision-id-in-use', 'The prior decision has different inputs or a different head', 409)
                return decode(former[3])
            parent = None
            if repair_incident_scope.previous is not None:
                previous = store.execute('SELECT statement FROM issued WHERE request=? AND principal=?',
                                         (repair_incident_scope.previous, reader)).fetchone()
                parent = decode(previous[0]) if previous else None
            clause_edition = load_clause_release(store, clause_version, clause_head)
            if building_pointer is not None and repair_incident_scope.clause_edition_id is None \
                    and repair_incident_scope.options.get('building_release') is None:
                # A building pinned by adjudication is served its own release as a
                # complete catalog: its rows, grants and rule settings are the ones
                # that were enabled, so the global latest-object authority and the
                # head policy cannot silently supersede the previous caliber of a
                # held building (the shared-new-name contamination trap).
                clause_edition = replace(
                    clause_edition,
                    authority={record['id']: record for record in clause_edition.warranty_provision_records},
                    live_settings=clause_edition.clause_rules,
                    building_pointer=building_pointer)
            elif building_pointer is not None:
                clause_edition = replace(clause_edition, building_pointer=building_pointer)
            statement = evaluate_clause(clause_edition, None, parent)
            store.execute('INSERT INTO issued VALUES (?,?,?,?,?)', (repair_incident_scope.clause_token, reader, clause_payload, clause_head, encode(statement)))
        return statement


def resolve_query_building(options, head_rules):
    raw = options.get('building') if isinstance(options, dict) else None
    if not isinstance(raw, str) or not raw.strip():
        raw = head_rules.get('building_default', '')
    if not isinstance(raw, str) or not raw.strip():
        return None
    return raw.strip().casefold()
