import unittest

from obs_ws import (
    ObsWebSocketError,
    build_authentication,
    validate_obs_url,
)


class ObsWebSocketTests(unittest.TestCase):
    def test_authentication_is_deterministic_and_base64(self):
        token = build_authentication("secret", "salt", "challenge")
        self.assertEqual(len(token), 44)
        self.assertTrue(token.endswith("="))
        self.assertEqual(token, build_authentication("secret", "salt", "challenge"))

    def test_local_websocket_url_is_accepted(self):
        self.assertEqual(validate_obs_url("ws://127.0.0.1:4455"), "ws://127.0.0.1:4455")
        self.assertEqual(validate_obs_url("ws://localhost:4455"), "ws://localhost:4455")

    def test_remote_host_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_obs_url("ws://192.168.1.25:4455")

    def test_url_without_port_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_obs_url("ws://127.0.0.1")

    def test_credentials_in_url_are_rejected(self):
        with self.assertRaises(ValueError):
            validate_obs_url("ws://user:pass@127.0.0.1:4455")


if __name__ == "__main__":
    unittest.main()
