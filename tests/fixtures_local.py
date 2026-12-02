from tempfile import TemporaryDirectory
import json
from pathlib import Path
from unittest import TestCase

from property_warranty.contracts import WarrantyProvisionReader, RepairIncidentScope
from property_warranty.portal import WarrantyProvisionDesk
from property_warranty.repair_dialogue.service import parse_clause_query

SAMPLE = Path(__file__).resolve().parents[1] / 'sample_data' / 'field_catalog.json'


class CatalogCase(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'catalog.state'
        self.portal = WarrantyProvisionDesk(self.path)
        self.sample = json.loads(SAMPLE.read_text(encoding='utf-8'))
        self.request = self.sample['request']
        self.clause_as_of = self.request['at']
        self.reader = WarrantyProvisionReader('default-reader', ('public',))
        self.portal.seed(SAMPLE)
        self.clause_edition = self.portal.clause_registry.clause_snapshot()
        self.first = self.sample['initial']['upsert'][0]

    def clause_request_body(self, **clause_changes):
        original = dict(self.request)
        for external, internal in (('query', 'clause_query_value'), ('at', 'clause_as_of'), ('revision', 'clause_edition_id')):
            if internal in clause_changes:
                clause_changes[external] = clause_changes.pop(internal)
        if 'options' in clause_changes:
            clause_changes['options'] = original['options'] | clause_changes['options']
        return original | clause_changes

    def parse_clause_query(self, **clause_changes):
        return parse_clause_query(RepairIncidentScope.from_body(self.clause_request_body(**clause_changes), self.reader), self.clause_edition.clause_rules)

    def perform(self, **clause_changes):
        return self.portal.search(self.clause_request_body(**clause_changes), self.reader)

    def amend_clause(self, clause_edition_id=1, **clause_changes):
        if 'clause_rules' in clause_changes:
            clause_changes['settings'] = clause_changes.pop('clause_rules')
        return self.portal.clause_registry.publish({'base': clause_edition_id, 'operation_id': f'change-{clause_edition_id}'} | clause_changes)

    def clause_record(self, clause_position=0):
        key = self.sample['initial']['upsert'][clause_position]['id']
        return next(warranty_provision for warranty_provision in self.clause_edition.warranty_provision_records if warranty_provision['id'] == key)
