"""Narrative regression: paired clause rollout with per-building adjudication.

Story encoded here (see sample_data/building_rollout.json):

* The maintenance desk submits one batch of leakage clauses carrying a new
  shared repair name (``夜间报修``).  Each participating building contributes a
  paired 受理(intake) + 免责(disclaimer) version.
* 甲楼(jia)'s new disclaimer is not approved, so that pair's swap fails for jia:
  jia stays on its previous enabled release and the old phrasing still reaches
  the old clauses.
* 乙楼(yi)'s pair is fully approved; yi serves the new name and new caliber
  tonight.
* 丙楼(bing) did not join the revision and keeps the old phrasing/clause.
* The two buildings share the new repair name; adjudication scopes the new
  release (and its alias) to eligible buildings only, so enabling yi can never
  rewrite jia's caliber.
* A lost receipt retried with the same operation_id applies the batch once.
"""

import io
import json
import sys
import threading
import unittest
from contextlib import redirect_stdout
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from property_warranty.building_rollout import adjudicate_rollout, read_rollout_spec
from property_warranty.building_rollout.service import adjudicate_publication
from property_warranty.contracts import Rejected, WarrantyProvisionReader
from property_warranty.portal import WarrantyProvisionDesk
from property_warranty.server import Credentials, make_server
from property_warranty.__main__ import main

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = ROOT / 'sample_data' / 'building_rollout.json'
BATCH = ROOT / 'sample_data' / 'building_rollout_batch.json'


def load_bundle():
    return json.loads(SCENARIO.read_text(encoding='utf-8'))


class RolloutCase(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'rollout.sqlite'
        self.bundle = load_bundle()
        self.desk = WarrantyProvisionDesk(self.path)
        self.actor = WarrantyProvisionReader('rollout-agent', ('public',))
        self.desk.seed(SCENARIO)
        self.published = self.desk.clause_registry.publish(self.bundle['rollout'])

    def answer(self, name, request_id=None):
        body = dict(self.bundle['queries'][name])
        if request_id is not None:
            body['request_id'] = request_id
        return self.desk.search(body, self.actor)

    def item_ids(self, reply):
        return {item['warranty_clause']: item for item in reply['items']}


class TestAdjudicationReceipt(RolloutCase):
    def test_publish_result_reconciles_with_building_enablement(self):
        rollout = self.published['rollout']
        self.assertEqual(self.published['revision'], 2)
        self.assertEqual(rollout['state'], 'partial')
        self.assertEqual(rollout['enabled_buildings'], ['yi'])
        self.assertEqual(rollout['held_buildings'], ['jia'])
        self.assertEqual(rollout['pinned_buildings'], ['bing'])
        self.assertEqual(rollout['building_releases'],
                         {'bing': 1, 'jia': 1, 'yi': 2})
        self.assertEqual(self.published['building_releases'],
                         {'bing': 1, 'jia': 1, 'yi': 2})

        decisions = {d['building']: d for d in rollout['decisions']}
        jia = decisions['jia']
        self.assertEqual(jia['state'], 'held')
        self.assertFalse(jia['enabled'])
        self.assertEqual(jia['release'], 1)
        self.assertEqual(jia['previous_release'], None)
        self.assertIn('pair-member-unapproved:disclaimer:jia-disclaimer-v2', jia['reasons'])
        jia_pair = jia['pairs'][0]
        self.assertEqual(jia_pair['pair_id'], 'jia-repair-pair')
        self.assertEqual(jia_pair['state'], 'failed')
        verdicts = {m['role']: m for m in jia_pair['members']}
        self.assertEqual(verdicts['intake']['state'], 'ready')
        self.assertEqual(verdicts['disclaimer']['state'], 'unapproved')
        self.assertFalse(verdicts['disclaimer']['approved'])

        yi = decisions['yi']
        self.assertEqual(yi['state'], 'enabled')
        self.assertTrue(yi['enabled'])
        self.assertEqual(yi['release'], 2)
        self.assertEqual({p['state'] for p in yi['pairs']}, {'approved'})

        bing = decisions['bing']
        self.assertEqual(bing['state'], 'pinned')
        self.assertEqual(bing['release'], 1)

        # The persisted building map matches the receipt exactly.
        status = self.desk.building_status()
        self.assertEqual({b: row['release'] for b, row in status['building_releases'].items()},
                         rollout['building_releases'])
        health = self.desk.health()
        self.assertEqual(health['release'], 2)
        self.assertEqual({b: row['release'] for b, row in health['building_releases'].items()},
                         rollout['building_releases'])

    def test_retry_with_lost_receipt_applies_batch_once(self):
        repeated = self.desk.clause_registry.publish(self.bundle['rollout'])
        self.assertEqual(repeated, self.published)
        self.assertEqual(self.desk.clause_registry.current_clause(), 2)

        # A new process reopening the durable database replays the frozen receipt.
        reopened = WarrantyProvisionDesk(self.path)
        replayed = reopened.clause_registry.publish(self.bundle['rollout'])
        self.assertEqual(replayed, self.published)
        self.assertEqual(reopened.clause_registry.current_clause(), 2)
        status = reopened.building_status()
        self.assertEqual(status['building_releases']['yi']['release'], 2)
        self.assertEqual(status['building_releases']['jia']['release'], 1)


class TestBuildingScopedAnswers(RolloutCase):
    def test_jia_keeps_previous_version_with_original_phrasing(self):
        reply = self.answer('jia_old_phrasing', 'jia-old-after-rollout')
        self.assertEqual(reply['state'], 'warranty-cited')
        self.assertEqual((reply['release'], reply['building_release'], reply['live_release']),
                         (1, 1, 2))
        items = self.item_ids(reply)
        self.assertIn('jia-intake-v1', items)
        self.assertEqual(items['jia-intake-v1']['row_version'], 1)
        self.assertIn('within 24 hours', items['jia-intake-v1']['citation']['quote'])
        self.assertIn('jia-disclaimer-v1', items)
        self.assertEqual(items['jia-disclaimer-v1']['row_version'], 1)
        # No new-version row may be served to the held building.
        self.assertNotIn('jia-intake-v2', items)
        self.assertNotIn('jia-disclaimer-v2', items)
        self.assertTrue(all(item['row_version'] == 1 for item in reply['items']))

    def test_yi_serves_new_shared_name_and_new_caliber_tonight(self):
        reply = self.answer('yi_new_name_tonight', 'yi-new-after-rollout')
        self.assertEqual(reply['state'], 'warranty-cited')
        self.assertEqual((reply['release'], reply['building_release']), (2, 2))
        rewrite = next(change for change in reply['rewrites']
                       if change.get('rule') == 'published-alias')
        self.assertEqual(rewrite['before'], '夜间报修')
        self.assertEqual(rewrite['after'], 'urgent leak intake tonight')
        items = self.item_ids(reply)
        self.assertIn('yi-intake-v2', items)
        self.assertEqual(items['yi-intake-v2']['row_version'], 2)
        self.assertIn('within 2 hours tonight', items['yi-intake-v2']['citation']['quote'])
        self.assertIn('yi-disclaimer-v2', items)
        self.assertTrue(all(item['row_version'] == 2 for item in reply['items']))

    def test_shared_new_name_cannot_change_jia_caliber(self):
        # The contamination probe: jia uses the very same new repair name that
        # yi is enabled for.  jia is pinned to release 1, whose dictionary has
        # no such alias and whose rows carry the old caliber only.
        reply = self.answer('jia_shared_new_name_probe', 'jia-probe-after-rollout')
        self.assertEqual(reply['release'], 1)
        self.assertEqual(reply['building_release'], 1)
        self.assertEqual(reply['items'], [])
        self.assertEqual(reply['state'], 'refer-to-property-desk')
        self.assertEqual(reply['reasons'].get('no-match'), 1)
        self.assertIn('handoff', reply)

        # And the old phrasing still returns the old answer in the same state.
        old = self.answer('jia_old_phrasing', 'jia-old-probe-constant')
        self.assertEqual(old['state'], 'warranty-cited')
        self.assertIn('jia-intake-v1', self.item_ids(old))

    def test_non_participating_bing_still_finds_original_clause(self):
        reply = self.answer('bing_old_phrasing', 'bing-old-after-rollout')
        self.assertEqual(reply['state'], 'warranty-cited')
        self.assertEqual((reply['release'], reply['building_release']), (1, 1))
        items = self.item_ids(reply)
        self.assertEqual(set(items), {'bing-intake-v1'})
        self.assertEqual(items['bing-intake-v1']['row_version'], 1)
        self.assertIn('within 36 hours', items['bing-intake-v1']['citation']['quote'])

    def test_answers_survive_process_restart(self):
        reopened = WarrantyProvisionDesk(self.path)
        yi = reopened.search(self.bundle['queries']['yi_new_name_tonight']
                             | {'request_id': 'restart-yi'}, self.actor)
        jia = reopened.search(self.bundle['queries']['jia_old_phrasing']
                              | {'request_id': 'restart-jia'}, self.actor)
        self.assertEqual(yi['release'], 2)
        self.assertIn('yi-intake-v2', {i['warranty_clause'] for i in yi['items']})
        self.assertEqual(jia['release'], 1)
        self.assertIn('jia-intake-v1', {i['warranty_clause'] for i in jia['items']})


class TestRolloutHttp(unittest.TestCase):
    """HTTP entry point: authorization, route catalog and end-to-end calls."""

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'rollout-http.sqlite'
        self.bundle = load_bundle()
        self.desk = WarrantyProvisionDesk(self.path)
        self.desk.seed(SCENARIO)
        self.httpd = make_server(self.desk, credentials=Credentials('rollout-admin-key', ()))
        thread = threading.Thread(target=self.httpd.serve_forever,
                                  kwargs={'poll_interval': 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1)
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.origin = f'http://127.0.0.1:{self.httpd.server_port}'

    def call(self, path, data=None, credential=None):
        headers = {'Content-Type': 'application/json'} if data is not None else {}
        if credential:
            headers['Authorization'] = 'Bearer ' + credential
        body = None if data is None else json.dumps(data).encode('utf-8')
        request = Request(self.origin + path, data=body, headers=headers)
        try:
            response = urlopen(request, timeout=3)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.loads(response.read())

    def test_routes_and_building_status(self):
        status, routes = self.call('/routes')
        self.assertEqual(status, 200)
        self.assertIn('/api/buildings', routes['routes']['GET'])
        status, health = self.call('/healthz')
        self.assertEqual(status, 200)
        self.assertEqual(health['release'], 1)
        self.assertEqual(health['building_releases'], {})
        status, buildings = self.call('/api/buildings')
        self.assertEqual(status, 200)
        self.assertEqual(buildings['release'], 1)
        self.assertEqual(buildings['building_releases'], {})
        status, alias = self.call('/api/building-releases')
        self.assertEqual(status, 200)
        self.assertEqual(alias['building_releases'], {})

    def test_http_publish_adjudicates_and_answers(self):
        status, denied = self.call('/api/releases', self.bundle['rollout'])
        self.assertEqual((status, denied['error']), (403, 'operator-required'))

        status, published = self.call('/api/releases', self.bundle['rollout'],
                                      'rollout-admin-key')
        self.assertEqual(status, 200)
        self.assertEqual(published['revision'], 2)
        self.assertEqual(published['rollout']['held_buildings'], ['jia'])
        self.assertEqual(published['rollout']['enabled_buildings'], ['yi'])

        status, buildings = self.call('/api/buildings')
        self.assertEqual(status, 200)
        self.assertEqual({b: row['release'] for b, row in buildings['building_releases'].items()},
                         {'bing': 1, 'jia': 1, 'yi': 2})

        status, jia = self.call('/api/warranty/answer', self.bundle['queries']['jia_old_phrasing'])
        self.assertEqual(status, 200)
        self.assertEqual(jia['state'], 'warranty-cited')
        self.assertEqual(jia['release'], 1)
        self.assertIn('jia-intake-v1', {i['warranty_clause'] for i in jia['items']})

        status, yi = self.call('/api/warranty/answer', self.bundle['queries']['yi_new_name_tonight'])
        self.assertEqual(status, 200)
        self.assertEqual(yi['release'], 2)
        self.assertIn('yi-intake-v2', {i['warranty_clause'] for i in yi['items']})

        # Lost receipt retry over HTTP is still one effective batch.
        status, replay = self.call('/api/releases', self.bundle['rollout'], 'rollout-admin-key')
        self.assertEqual(status, 200)
        self.assertEqual(replay['revision'], 2)
        self.assertEqual(replay, published)
        self.assertEqual(self.desk.clause_registry.current_clause(), 2)

    def test_unknown_bearer_is_rejected(self):
        connection = HTTPConnection(f'127.0.0.1:{self.httpd.server_port}', timeout=3)
        self.addCleanup(connection.close)
        connection.request('GET', '/api/buildings', headers={'Authorization': 'Bearer wrong'})
        response = connection.getresponse()
        self.assertEqual(response.status, 401)
        self.assertEqual(json.loads(response.read())['error'], 'invalid-token')


class TestPairAdjudicationRules(unittest.TestCase):
    def test_chinese_role_aliases_keep_held_building_on_previous_pointer(self):
        upserts = (
            {'id': 'jia-intake-2', 'area': '甲楼', 'approved': True,
             'clause_pair': 'jia-pair', 'clause_pair_role': '受理'},
            {'id': 'jia-disclaimer-2', 'area': '甲楼', 'approved': False,
             'clause_pair': 'jia-pair', 'clause_pair_role': '免责'},
        )
        adjudication = adjudicate_rollout(
            upserts=upserts, rollout=None, coverage=['甲楼'],
            pointers={'甲楼': 7}, base_release=8, new_release=9, operation_id='op-cn')
        self.assertEqual(adjudication.overall_state, 'all-held')
        decision = adjudication.decisions[0]
        self.assertEqual(decision.building, '甲楼')
        self.assertEqual(decision.state, 'held')
        self.assertEqual(decision.release, 7)
        self.assertTrue(any('pair-member-unapproved:disclaimer:jia-disclaimer-2' in reason
                            for reason in decision.reasons))

    def test_grouped_manifest_shape_enables_approved_building(self):
        spec = read_rollout_spec({'buildings': [{
            'building': 'c-block',
            'pairs': [{'pair_id': 'c-pair',
                       'roles': {'intake': 'c-intake-2', 'disclaimer': 'c-disclaimer-2'}}]}]})
        self.assertIsNotNone(spec)
        upserts = (
            {'id': 'c-intake-2', 'area': 'c-block', 'approved': True},
            {'id': 'c-disclaimer-2', 'area': 'c-block', 'approved': True},
        )
        adjudication = adjudicate_rollout(
            upserts=upserts, rollout=spec, coverage=['c-block'],
            pointers={}, base_release=3, new_release=4, operation_id='op-grouped')
        self.assertEqual(adjudication.enabled_buildings, ('c-block',))
        self.assertEqual(adjudication.building_releases['c-block'], 4)

    def test_manifest_can_reference_only_tagged_rows(self):
        spec = read_rollout_spec({'pairs': [{'pair_id': 'tagged-pair', 'building': 'd'}]})
        upserts = (
            {'id': 'd-in', 'area': 'd', 'approved': True,
             'clause_pair': 'tagged-pair', 'clause_pair_role': 'intake'},
            {'id': 'd-dis', 'area': 'd', 'approved': True,
             'clause_pair': 'tagged-pair', 'clause_pair_role': 'disclaimer'},
        )
        adjudication = adjudicate_rollout(
            upserts=upserts, rollout=spec, coverage=['d'], pointers={},
            base_release=1, new_release=2, operation_id='op-tagged')
        self.assertEqual(adjudication.enabled_buildings, ('d',))

    def test_service_facade_parses_and_adjudicates_publication(self):
        publication = {
            'operation_id': 'facade-op',
            'settings': {'building_coverage': ['e']},
            'rollout': {'pairs': [{'pair_id': 'e-pair', 'building': 'e',
                                    'roles': {'intake': 'e-in', 'disclaimer': 'e-dis'}}]},
            'upsert': [
                {'id': 'e-in', 'area': 'e', 'approved': True},
                {'id': 'e-dis', 'area': 'e', 'approved': True},
            ],
        }
        decision = adjudicate_publication(publication, base_release=5, new_release=6)
        self.assertEqual(decision.enabled_buildings, ('e',))
        self.assertEqual(decision.new_release, 6)

    def test_unrecognized_role_is_a_validation_failure(self):
        with self.assertRaises(Rejected) as fault:
            read_rollout_spec({'pairs': [{'pair_id': 'x', 'building': 'j',
                                          'roles': {'mystery-role': 'r1'}}]})
        self.assertEqual(fault.exception.code, 'invalid-pair-role')

    def test_invalid_alias_rollout_is_atomically_rejected(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        desk = WarrantyProvisionDesk(Path(temp.name) / 'guard.sqlite')
        desk.seed(SCENARIO)
        bad = dict(load_bundle()['rollout'])
        bad['operation_id'] = 'bad-alias-rollout'
        bad['settings'] = dict(bad['settings'])
        bad['settings']['repair_incident_scope_aliases'] = {'case 110': 'case'}
        with self.assertRaises(Rejected):
            desk.clause_registry.publish(bad)
        self.assertEqual(desk.clause_registry.current_clause(), 1)
        self.assertEqual(desk.building_status()['building_releases'], {})


class TestPinnedReleaseRuleConsistency(unittest.TestCase):
    """A held building is served its whole enabled release, rules included."""

    def test_new_policy_edition_floor_does_not_expire_held_old_clause(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        desk = WarrantyProvisionDesk(Path(temp.name) / 'rules.sqlite')
        actor = WarrantyProvisionReader('rule-tester', ('public',))
        old_row = {
            'id': 'j-old-intake', 'area': 'jia', 'approved': True,
            'clause_family': 'j-intake', 'clause_heading': 'Jia old intake',
            'clause_status': 'open', 'edition': 1, 'answer_key': 'old window',
            'publication': 'signed-handbook',
            'text': 'Jia intake uses the old window within 24 hours.',
            'warranty_provision_terms': ['jia old intake'],
            'warranty_provision_facets': ['ceiling seepage'],
            'warranty_provision_live_from': 1000,
            'warranty_provision_live_until': 2_000_000_000,
            'recorded_at': 1000, 'grants': ['public'], 'readers': [], 'deny_readers': [],
            'clause_notice_days': 1.0, 'repair_grade': 1.0,
            'attachment_limit': 1.0, 'estimated_review_hours': 1.0,
        }
        desk.clause_registry.publish({
            'base': 0, 'operation_id': 'rule-seed',
            'settings': {'building_coverage': ['jia'], 'building_default': 'jia',
                         'minimum_coverage': 0.34, 'minimum_citation_score': 0.5},
            'upsert': [old_row]})
        new_intake = dict(old_row, id='j-new-intake', edition=2, answer_key='new window',
                          text='Jia new intake uses the new window within 2 hours tonight.',
                          clause_pair='jp', clause_pair_role='intake', approved=True)
        new_disclaimer = dict(old_row, id='j-new-disclaimer', edition=2,
                              answer_key='new exemption',
                              text='Jia new disclaimer grants the new exemption.',
                              clause_pair='jp', clause_pair_role='disclaimer', approved=False)
        published = desk.clause_registry.publish({
            'base': 1, 'operation_id': 'rule-rollout',
            'settings': {'building_coverage': ['jia'], 'building_default': 'jia',
                         'minimum_coverage': 0.34, 'minimum_citation_score': 0.5,
                         'lowest_edition': 2,
                         'repair_incident_scope_aliases': {'新叫法': 'jia old intake'}},
            'rollout': {'pairs': [{'pair_id': 'jp', 'building': 'jia',
                                    'roles': {'intake': 'j-new-intake',
                                              'disclaimer': 'j-new-disclaimer'}}]},
            'upsert': [new_intake, new_disclaimer]})
        self.assertEqual(published['rollout']['held_buildings'], ['jia'])
        reply = desk.search({'query': 'jia old', 'at': 5000, 'request_id': 'rule-q',
                             'options': {'building': 'jia'}}, actor)
        self.assertEqual(reply['release'], 1)
        self.assertEqual(reply['building_release'], 1)
        ids = {item['warranty_clause'] for item in reply['items']}
        self.assertIn('j-old-intake', ids)
        self.assertNotIn('j-new-intake', ids)


class TestRolloutCli(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / 'cli.sqlite'
        self.bundle = load_bundle()

    def run_cli(self, argv):
        buffer = io.StringIO()
        old_argv = sys.argv
        sys.argv = ['property_warranty', *argv]
        try:
            with redirect_stdout(buffer):
                code = main()
        finally:
            sys.argv = old_argv
        text = buffer.getvalue().strip()
        return code, (json.loads(text) if text else None)

    def test_cli_seed_publish_status_and_request(self):
        code, seed = self.run_cli(['--db', str(self.db), 'seed', '--sample', str(SCENARIO)])
        self.assertEqual(code, 0)
        self.assertEqual(seed['revision'], 1)

        code, published = self.run_cli(['--db', str(self.db), 'publish', str(BATCH)])
        self.assertEqual(code, 0)
        self.assertEqual(published['rollout']['held_buildings'], ['jia'])
        self.assertEqual(published['rollout']['enabled_buildings'], ['yi'])

        code, status = self.run_cli(['--db', str(self.db), 'buildings'])
        self.assertEqual(code, 0)
        self.assertEqual(status['building_releases']['yi']['release'], 2)
        self.assertEqual(status['building_releases']['jia']['release'], 1)

        query_path = Path(self.temp.name) / 'jia-query.json'
        query_path.write_text(json.dumps(self.bundle['queries']['jia_old_phrasing']),
                              encoding='utf-8')
        code, answer = self.run_cli(['--db', str(self.db), 'request', str(query_path)])
        self.assertEqual(code, 0)
        self.assertEqual(answer['state'], 'warranty-cited')
        self.assertEqual(answer['release'], 1)
        self.assertIn('jia-intake-v1', {item['warranty_clause'] for item in answer['items']})


if __name__ == '__main__':
    unittest.main()
