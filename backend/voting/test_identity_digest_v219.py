"""The identity fingerprint helper does not perform or pretend verification."""
from unittest.mock import patch

from django.test import SimpleTestCase

from voting.identity_digest_v219 import (
    IdentityBindingUnavailable, fingerprint_verified_person,
    identity_fingerprint_ready,
)


class VerifiedPersonFingerprintV219Tests(SimpleTestCase):
    def test_off_by_default_and_no_key_material_in_errors(self):
        with patch.dict('os.environ', {'JOBIEW_IDENTITY_PERSON_HMAC_KEY_HEX': ''}):
            self.assertFalse(identity_fingerprint_ready())
            with self.assertRaises(IdentityBindingUnavailable) as ctx:
                fingerprint_verified_person('0012345678')
        self.assertNotIn('0012345678', str(ctx.exception))

    def test_requires_strong_hex_32_to_64_bytes_and_fails_closed(self):
        for key in ('plain-password-value', 'xyz', 'aa'*10, '0'*64,
                    'ab'*65, 'a'*65, ' ab'*32):
            with self.subTest(keylen=len(key)):
                with patch.dict('os.environ', {'JOBIEW_IDENTITY_PERSON_HMAC_KEY_HEX': key}):
                    self.assertFalse(identity_fingerprint_ready())
                    with self.assertRaises(IdentityBindingUnavailable):
                        fingerprint_verified_person('0012345678')
        with patch.dict('os.environ', {'JOBIEW_IDENTITY_PERSON_HMAC_KEY_HEX': 'ab'*32}):
            self.assertTrue(identity_fingerprint_ready())

    def test_stable_canonical_subject_and_key_rotation(self):
        original = '0001234567'
        with patch.dict('os.environ', {'JOBIEW_IDENTITY_PERSON_HMAC_KEY_HEX': 'ab'*32}):
            digest = fingerprint_verified_person(original)
            self.assertEqual(digest, fingerprint_verified_person(original))
            self.assertEqual(len(digest), 64)
            self.assertNotEqual(digest, fingerprint_verified_person('001234567'))
            self.assertNotEqual(digest, fingerprint_verified_person('1001234567'))
            self.assertNotIn(original, digest)
            self.assertEqual(digest, digest.lower())
        with patch.dict('os.environ', {'JOBIEW_IDENTITY_PERSON_HMAC_KEY_HEX': 'cd'*32}):
            rotated = fingerprint_verified_person(original)
        self.assertNotEqual(digest, rotated)

    def test_unverified_or_not_precanonicalized_subject_rejected_before_storage(self):
        with patch.dict('os.environ', {'JOBIEW_IDENTITY_PERSON_HMAC_KEY_HEX': 'ef'*32}):
            for raw in (None, '', '1234567', 'a'*257, ' 0012345678',
                        '0012345678 ', '0012 345678', '\n0012345678',
                        '۰۰۱۲۳۴۵۶۷۸', '0012345678\t'):
                with self.subTest(type=str(type(raw))):
                    with self.assertRaises(IdentityBindingUnavailable):
                        fingerprint_verified_person(raw)

    def test_domain_separation_and_cross_provider_portability(self):
        import hashlib
        import hmac
        canonical = 'canonical-issuer-supplied-subject'
        with patch.dict('os.environ', {'JOBIEW_IDENTITY_PERSON_HMAC_KEY_HEX': '12'*32}):
            derived = fingerprint_verified_person(canonical)
        raw_hmac = hmac.new(bytes.fromhex('12'*32),
                           canonical.encode('ascii'), hashlib.sha256).hexdigest()
        self.assertNotEqual(derived, raw_hmac)
        # No provider name is hashed. Canonical identities must be verified
        # upstream using a provider-specific, cryptographically checked adapter.
        self.assertEqual(len(derived), 64)
        self.assertNotIn(canonical, derived)
