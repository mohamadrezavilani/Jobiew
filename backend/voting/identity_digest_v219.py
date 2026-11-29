"""Cryptographic identifier binding primitive; NOT an identity verifier.

A future *provider-specific, signature-validated* adapter must first establish
the same canonical person identifier regardless of the trusted provider.
Never call this with user-supplied, unverified identity fields. No public URL
or callback is registered here; no raw identifiers or tokens are stored.
"""
import hashlib
import hmac
import os
import re


_PERSON_NAMESPACE = b'jobiew-identity-canonical-person-v1\x00'
_KEY_HEX = re.compile(r'[0-9a-fA-F]{64,128}\Z')


class IdentityBindingUnavailable(ValueError):
    """Intentionally generic: no identity material appears in the error."""


def _hmac_key():
    raw = os.environ.get('JOBIEW_IDENTITY_PERSON_HMAC_KEY_HEX', '')
    if (not _KEY_HEX.fullmatch(raw) or len(raw) % 2
            or set(raw.lower()) == {'0'}):
        raise IdentityBindingUnavailable('Identity fingerprint configuration unavailable')
    return bytes.fromhex(raw)


def identity_fingerprint_ready():
    """Readiness only. This does NOT mean any real provider is integrated."""
    try:
        _hmac_key()
    except IdentityBindingUnavailable:
        return False
    return True


def fingerprint_verified_person(verified_canonical_subject):
    """HMAC-SHA256 of an externally verified, provider-neutral person subject.

    The input must already be canonicalized and proven by a trusted issuer.
    Leading zeros are important and intentionally preserved. No provider name
    is mixed into the hash: with a common canonical subject, two issuers map
    to the same unique DB digest. This does NOT solve duplicate identities if
    providers cannot attest to one shared canonical person subject.
    """
    if (not isinstance(verified_canonical_subject, str)
            or not 8 <= len(verified_canonical_subject) <= 256
            or not verified_canonical_subject.isascii()
            or not verified_canonical_subject.isprintable()
            or any(ch.isspace() for ch in verified_canonical_subject)):
        raise IdentityBindingUnavailable('Invalid canonical identity subject')
    return hmac.new(
        _hmac_key(), _PERSON_NAMESPACE + verified_canonical_subject.encode('ascii'),
        hashlib.sha256,
    ).hexdigest()
