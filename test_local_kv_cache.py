"""All cache tests are synthetic; never launch llama.cpp or read user data."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import local_kv_cache as kv
import moral_core


class PublicKVTests(unittest.TestCase):
    def test_seed_uses_only_canonical_public_constants(self):
        self.assertEqual(kv.public_seed_messages(), [
            {"role": "system", "content": moral_core.local_public_prefix()},
            {"role": "user", "content": "Reply OK."},
        ])
        for private in ("POCO F6", "Termux", "Android", "Private owner moral preferences:"):
            self.assertNotIn(private, kv.public_seed_messages()[0]["content"])

    def test_create_seals_and_validates(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            target = root / "synthetic"
            def seed(cmd, directory):
                (directory / kv.CACHE_NAME).write_bytes(b"synthetic")
                return 7, 9
            with patch.object(kv, "_seed", side_effect=seed):
                result = kv._create(root, target, "synthetic", [])
            try:
                self.assertEqual(result["tokens"], 7)
                self.assertEqual(target.stat().st_mode & 0o777, 0o500)
                self.assertEqual((target / kv.CACHE_NAME).stat().st_mode & 0o777, 0o400)
                self.assertIsNone(kv._verify(target, "other"))
                self.assertIsNotNone(kv._verify(target, "synthetic"))
                cache = target / kv.CACHE_NAME
                cache.chmod(0o600)
                cache.write_bytes(b"corrupted")
                cache.chmod(0o400)
                self.assertIsNone(kv._verify(target, "synthetic"))
            finally:
                target.chmod(0o700)

    def test_symlink_and_writable_paths_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            actual = root / "actual"
            actual.mkdir(mode=0o700)
            link = root / "link"
            link.symlink_to(actual, target_is_directory=True)
            self.assertIsNone(kv._verify(actual, "x"))
            self.assertIsNone(kv._verify(link, "x"))

    def test_restore_only_on_exact_loopback(self):
        cache = {"tokens": 12, "bytes": 30}
        result = {"id_slot": 0, "filename": kv.CACHE_NAME, "n_restored": 12, "n_read": 30}
        with patch.object(kv, "_post", return_value=result) as post:
            self.assertFalse(kv.restore_public_cache({"url": "https://remote.invalid"}, cache))
            post.assert_not_called()
            self.assertTrue(kv.restore_public_cache({"url": kv.LIVE_URL}, cache))
            self.assertEqual(post.call_args.args[2], "/slots/0?action=restore")
            self.assertEqual(post.call_args.args[3], {"filename": kv.CACHE_NAME})
        with patch.object(kv, "_post", return_value={**result, "n_restored": 11}):
            self.assertFalse(kv.restore_public_cache({"url": kv.LIVE_URL}, cache))

    def test_disabled_never_hashes_or_launches(self):
        with patch.dict(os.environ, {"BRAIN_LOCAL_KV_CACHE": "0"}), \
             patch.object(kv, "_identity") as identity, patch.object(kv, "_seed") as seed:
            self.assertIsNone(kv.prepare_public_cache([]))
            identity.assert_not_called()
            seed.assert_not_called()

    def test_identity_changes_with_binary_model_and_prompt(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            binary, model = root / "server", root / "model"
            binary.write_bytes(b"binary")
            model.write_bytes(b"model")
            cmd = [str(binary), "--model", str(model)]
            old = kv._identity(cmd)
            model.write_bytes(b"other")
            self.assertNotEqual(old, kv._identity(cmd))
            old = kv._identity(cmd)
            with patch.object(moral_core, "LOCAL_MORAL_INSTRUCTIONS", "changed"):
                self.assertNotEqual(old, kv._identity(cmd))

if __name__ == "__main__":
    unittest.main()
