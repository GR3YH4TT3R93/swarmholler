import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import actions
import federation
import releases
import scimag
import scry_lookup


class Routing(unittest.TestCase):
    def test_interleaves_and_groups_exact_hashes(self):
        a = {"md5": "a", "source_id": 42}
        b = {"md5": "b", "source_id": 43}
        other = {"source_id": "iacr:2025/011"}
        self.assertEqual(
            list(federation.merge([[a, b], [other, dict(a)]])), [a, other, b]
        )

    def test_catalog_routing(self):
        with patch.object(scry_lookup, "lookup", return_value=[]) as request:
            federation.remote("category theory", "", "", 10)
            self.assertEqual(
                {x.args[4] for x in request.call_args_list},
                {"journals", "files", "metadata"},
            )
            request.reset_mock()
            federation.remote("10.1145/359340.359342", "", "", 10)
            self.assertEqual(request.call_count, 1)
            self.assertEqual(request.call_args.args[4], "journals")

    def test_local_doi_without_fulltext(self):
        with (
            patch.object(federation, "installed", return_value=[]),
            patch.object(scimag, "lookup", return_value=[]),
            patch.object(federation.aa_dois, "contains", return_value=True),
        ):
            rows = federation.local(None, "all", "10.1234/example")
            self.assertEqual(rows[0]["source_id"], "scihub:10.1234/example")
            self.assertNotIn("md5", rows[0])

    def test_id_boundaries(self):
        with patch.object(releases, "ref", side_effect=lambda key: {"name": key[1]}):
            for family, key, name in [
                ("fiction", 999, "f_0.torrent"),
                ("nonfiction", 999, "r_000.torrent"),
                ("nonfiction", 1000, "r_1000.torrent"),
            ]:
                self.assertEqual(
                    releases.libgen_release({"source_id": f"libgenrs:{family}:{key}"})[
                        "name"
                    ],
                    name,
                )

    def test_mismatch_prevents_retrieval(self):
        with (
            patch.object(actions, "sources", return_value=[{"source_id": 100}]),
            patch.object(actions.retrieval, "download") as download,
        ):
            result = actions.save({"mode": "file", "md5": "a" * 32, "id": "101"}, None)
            self.assertIn("error", result)
            download.assert_not_called()

    def test_manifest_returns_verified_torrent(self):
        import hashlib

        info = b"d6:lengthi3e4:name1:x12:piece lengthi16384e6:pieces0:e"
        torrent = b"d8:announce3:url4:info" + info + b"e"
        hit = {
            "source_id": 7,
            "btih": hashlib.sha1(info).hexdigest(),
            "name": "../odd name.torrent",
        }
        with (
            TemporaryDirectory() as tmp,
            patch.object(actions, "sources", return_value=[hit]),
            patch.object(actions, "cached_manifest") as cached,
        ):
            path = Path(tmp) / "x.torrent"
            path.write_bytes(torrent)
            cached.return_value = path
            name, data = actions.manifest({"md5": "a" * 32, "id": "7"}, None)
            self.assertEqual(name, "odd_name.torrent")
            self.assertEqual(data, torrent)
            hit["btih"] = "c" * 40
            with self.assertRaises(ValueError):
                actions.manifest({"md5": "a" * 32, "id": "7"}, None)

    def test_manifest_requires_unique_mapping(self):
        with (
            patch.object(actions, "sources", return_value=[{"source_id": 100}]),
            patch.object(actions, "cached_manifest") as cached,
        ):
            with self.assertRaises(ValueError):
                actions.manifest({"md5": "a" * 32, "id": "101"}, None)
            with self.assertRaises(ValueError):
                actions.manifest({"md5": ["a" * 32], "id": "100"}, None)
            cached.assert_not_called()

    def test_scimag_disagreement(self):
        with (
            patch.object(scimag, "lookup", return_value=[{"md5": "b" * 32}]),
            patch.object(actions.scimag_fetch, "download") as fetch,
        ):
            result = actions.save(
                {"mode": "scimag", "md5": "a" * 32, "doi": "10.1234/example"}, None
            )
            self.assertIn("error", result)
            fetch.assert_not_called()

    def test_local_paper_action(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(actions, "DOWNLOADS", Path(tmp)),
            patch.object(
                actions.open_papers, "download", return_value=Path(tmp) / "ok.pdf"
            ) as fetch,
        ):
            self.assertIn(
                "path", actions.save({"mode": "open", "doi": "10.1234/example"}, None)
            )
            fetch.assert_called_once_with("10.1234/example", Path(tmp))

    def test_native_md5_filename_and_packed_release(self):
        hit = {
            "md5": "d" * 32,
            "torrent_paths": [
                {"torrent_path": "external/libgen_li_comics/c_1133000.torrent"}
            ],
        }
        with patch.object(
            releases, "ref", return_value={"group_name": "libgen_li_comics"}
        ):
            (row,) = releases.native_releases(hit)
            self.assertTrue(row["match_hash"])
            hit["torrent_paths"][0]["file_level2"] = "packed.pdf"
            self.assertFalse(list(releases.native_releases(hit)))

    def test_overlapping_libgen_names(self):
        import json

        with TemporaryDirectory() as folder:
            name = "f_2535000.torrent"
            inventory = Path(folder) / "inventory.json"
            inventory.write_text(
                json.dumps(
                    [
                        dict(
                            btih=c * 40,
                            display_name=name,
                            group_name=g,
                            url="https://example.org/torrents/external/"
                            + g
                            + "/"
                            + name,
                        )
                        for c, g in [("a", "libgen_li_fic"), ("b", "libgen_rs_fic")]
                    ]
                )
            )
            with patch.object(releases, "INVENTORY", inventory):
                self.assertIsNone(releases.ref(name))
                self.assertEqual(
                    releases.libgen_release(dict(source_id="libgenrs:fiction:2535001"))[
                        "btih"
                    ],
                    "b" * 40,
                )
                self.assertEqual(
                    releases.ref("external/libgen_li_fic/" + name)["btih"], "a" * 40
                )
