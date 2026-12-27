"""One optional platform passkey. Only the public registration lives on the PC."""
import json
import os
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

from webauthn import (
    base64url_to_bytes, generate_authentication_options, generate_registration_options,
    options_to_json, verify_authentication_response, verify_registration_response,
)
from webauthn.helpers import bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorAttachment, AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor,
    ResidentKeyRequirement, UserVerificationRequirement,
)


class PhoneKey:
    def __init__(self, path, host, login):
        self.path = Path(path) if path is not None else None
        self.host, self.login = host, login
        self.rp = urlsplit('https://' + host).hostname
        self.record = None
        self.pending = {}
        if self.path is not None:
            try:
                saved = json.loads(self.path.read_text(encoding='utf-8'))
                if not all(isinstance(saved[k], str) and saved[k]
                           for k in ('id', 'key', 'user', 'peer', 'host', 'login')):
                    raise ValueError()
                if type(saved['count']) is not int or saved['count'] < 0:
                    raise ValueError()
                self.record = saved
            except FileNotFoundError:
                pass
            except (OSError, ValueError, KeyError, TypeError):
                # Never silently downgrade an existing installation to PIN access.
                self.record = {}

    @property
    def enabled(self):
        return self.record is not None

    def matches(self, peer):
        r = self.record
        return bool(r and peer and (r['host'], r['login'], r['peer']) ==
                    (self.host, self.login, peer))

    def _save(self, record):
        if self.path is None:
            raise ValueError('Passkey storage is disabled')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(record), encoding='utf-8')
        os.replace(temp, self.path)
        self.record = record

    def forget(self):
        if self.path is not None:
            self.path.unlink(missing_ok=True)
        self.pending.clear()
        self.record = None

    def create_options(self):
        if self.enabled or self.path is None:
            return None
        opts = generate_registration_options(
            rp_id=self.rp, rp_name='Skydive Remote', user_id=secrets.token_bytes(32),
            user_name='PC remote', user_display_name='Skydive Remote on PC',
            timeout=60000, authenticator_selection=AuthenticatorSelectionCriteria(
                authenticator_attachment=AuthenticatorAttachment.PLATFORM,
                resident_key=ResidentKeyRequirement.REQUIRED, require_resident_key=True,
                user_verification=UserVerificationRequirement.REQUIRED))
        return json.loads(options_to_json(opts))

    def register(self, options, response, origin, peer):
        if self.enabled or not peer or not options or not isinstance(response, dict):
            raise ValueError()
        verified = verify_registration_response(
            credential=response, expected_challenge=base64url_to_bytes(options['challenge']),
            expected_rp_id=self.rp, expected_origin=origin, require_user_verification=True)
        self._save(dict(host=self.host, login=self.login, peer=peer,
                        id=bytes_to_base64url(verified.credential_id),
                        key=bytes_to_base64url(verified.credential_public_key),
                        count=verified.sign_count, user=options['user']['id']))

    def options(self, peer):
        if not self.matches(peer):
            return None
        opts = generate_authentication_options(
            rp_id=self.rp, timeout=60000,
            allow_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(self.record['id']))],
            user_verification=UserVerificationRequirement.REQUIRED)
        result = json.loads(options_to_json(opts))
        now = time.monotonic()
        self.pending = {k: expiry for k, expiry in self.pending.items() if expiry > now}
        if len(self.pending) >= 12:
            self.pending.pop(next(iter(self.pending)))
        self.pending[result['challenge']] = now + 180
        return result

    def authenticate(self, hello, origin, peer):
        if not self.matches(peer):
            return False
        challenge, response = hello.get('challenge'), hello.get('assertion')
        if not isinstance(challenge, str) or not isinstance(response, dict):
            return False
        if self.pending.pop(challenge, 0) <= time.monotonic():
            return False
        r = self.record
        if response.get('id') != r['id'] or response.get('rawId') != r['id']:
            return False
        if response['response'].get('userHandle') not in (None, r['user']):
            return False
        result = verify_authentication_response(
            credential=response, expected_challenge=base64url_to_bytes(challenge),
            expected_origin=origin, expected_rp_id=self.rp,
            credential_public_key=base64url_to_bytes(r['key']),
            credential_current_sign_count=r['count'], require_user_verification=True)
        if result.new_sign_count != r['count']:
            self._save(dict(r, count=result.new_sign_count))
        return True
