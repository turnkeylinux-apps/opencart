#!/usr/bin/python3
"""Check the first-login address and administrator email contract."""

import importlib.util
import pathlib
import sys
import types
import unittest
from unittest.mock import patch

root = pathlib.Path(__file__).resolve().parents[1]
cache = types.SimpleNamespace(read=lambda key: '', write=lambda key, value: None)
lib = types.ModuleType('libinithooks')
lib.inithooks_cache = cache
dialog_module = types.ModuleType('libinithooks.dialog_wrapper')
mysql_module = types.ModuleType('mysqlconf')
dialog_module.Dialog = object
mysql_module.MySQL = object
sys.modules.update({'libinithooks': lib, 'libinithooks.dialog_wrapper': dialog_module,
                    'mysqlconf': mysql_module})
spec = importlib.util.spec_from_file_location(
    'opencart_firstboot', root / 'overlay/usr/lib/inithooks/bin/opencart.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class MailDatabase:
    def __init__(self, admin, store):
        self.admin = admin
        self.store = store

    def execute(self, query, args=None, output=False):
        if query.startswith('SELECT email'):
            return [{'email': self.admin}]
        if query.startswith('UPDATE opencart.oc_setting'):
            if self.store in ('admin@example.com', self.admin):
                self.store = args[0]
        elif query.startswith('UPDATE opencart.oc_user SET email'):
            self.admin = args[0]


class FirstBootTests(unittest.TestCase):
    def run_helper(self, db, entered_email=None):
        observed = []

        class Dialog:
            def __init__(self, title):
                pass

            def get_email(self, title, message, default):
                observed.append(default)
                return default if entered_email is None else entered_email

        args = ['opencart.py', '--pass=synthetic', '--domain=shop.example.test']
        result = types.SimpleNamespace(stdout='hashed')
        with patch.object(sys, 'argv', args), patch.object(module, 'Dialog', Dialog), \
             patch.object(module, 'MySQL', return_value=db), \
             patch.object(module, 'update_configuration'), \
             patch.object(module.subprocess, 'run', return_value=result):
            module.main()
        return observed

    def test_existing_admin_email_is_offered_on_reconfiguration(self):
        db = MailDatabase('owner@example.test', 'owner@example.test')
        self.assertEqual(self.run_helper(db), ['owner@example.test'])
        self.assertEqual((db.admin, db.store), ('owner@example.test', 'owner@example.test'))

    def test_placeholder_and_unchanged_store_email_follow_admin(self):
        for original in ('admin@example.com', 'owner@example.test'):
            with self.subTest(original=original):
                db = MailDatabase('owner@example.test', original)
                self.run_helper(db, 'new@example.test')
                self.assertEqual((db.admin, db.store), ('new@example.test', 'new@example.test'))

    def test_custom_store_email_is_preserved(self):
        db = MailDatabase('owner@example.test', 'sales@example.test')
        self.run_helper(db, 'new@example.test')
        self.assertEqual((db.admin, db.store), ('new@example.test', 'sales@example.test'))

    def test_store_address_accepts_reachable_authority(self):
        self.assertEqual(module.store_address('https://Shop.Example.Test:8443/'),
                         ('shop.example.test:8443', None))
        for invalid in ('DEFAULT', 'www.example.com', 'https://shop.test/path',
                        'http://shop.test', 'user@shop.test'):
            with self.subTest(invalid=invalid):
                self.assertIsNotNone(module.store_address(invalid)[1])


if __name__ == '__main__':
    unittest.main()
