from dataclasses import dataclass
from hashlib import sha256

from ..building_rollout.contracts import RolloutSpec, read_rollout_spec
from ..contracts import Rejected, encode, identifier, integer, object_value, words


@dataclass(frozen=True)
class WarrantyProvisionAmendment:
    clause_version: int
    operation_id: str
    upserts: tuple[dict, ...]
    withdrawals: tuple[str, ...]
    revocations: tuple[str, ...]
    clause_rules: dict
    rollout: RolloutSpec | None = None

    @classmethod
    def from_body(cls, clause_request_body):
        clause_request_body = object_value(clause_request_body, 'publication')
        unknown = clause_request_body.keys() - {
            'base', 'operation_id', 'upsert', 'remove', 'ban', 'settings',
            'rollout', 'building_rollout', 'rollout_plan', 'pair_rollout', 'building_rollouts',
            'pairs', 'clause_pairs', 'pair_set', 'building_pairs', 'rollouts', 'buildings',
        }
        if unknown:
            raise Rejected('unknown-fields', 'unsupported publication fields: ' + ', '.join(sorted(unknown)))
        warranty_provision_records = clause_request_body.get('upsert', [])
        if not isinstance(warranty_provision_records, list) or len(warranty_provision_records) > 3000:
            raise Rejected('invalid-rows', 'upsert must be a list of at most 3000 records')
        if any(not isinstance(warranty_provision, dict) for warranty_provision in warranty_provision_records):
            raise Rejected('invalid-rows', 'each row must be an object')
        clause_options = tuple(identifier(warranty_provision.get('id'), 'id') for warranty_provision in warranty_provision_records)
        withdrawn = tuple(identifier(key, 'remove') for key in words(clause_request_body.get('remove', []), 'remove'))
        banned = tuple(identifier(key, 'ban') for key in words(clause_request_body.get('ban', []), 'ban'))
        all_ids = (*clause_options, *withdrawn, *banned)
        if len(all_ids) != len(set(all_ids)):
            raise Rejected('overlapping-publication', 'an identifier may appear only once in an amendment')
        clause_rules = object_value(clause_request_body.get('settings', {}), 'settings')
        if not all_ids and not clause_rules:
            raise Rejected('empty-publication', 'an amendment requires at least one change')
        if any(key.startswith('_') for key in clause_rules):
            raise Rejected('invalid-settings', 'internal settings are reserved')
        for warranty_provision in warranty_provision_records:
            if any(key.startswith('_') for key in warranty_provision):
                raise Rejected('invalid-rows', 'internal row fields are reserved')
        rollout = read_rollout_spec(clause_request_body)
        return cls(integer(clause_request_body.get('base'), 'base'), identifier(clause_request_body.get('operation_id'), 'operation_id'),
                   tuple(warranty_provision_records), withdrawn, banned, clause_rules, rollout)


def clause_fingerprint(value):
    return sha256(encode(value).encode()).hexdigest()
