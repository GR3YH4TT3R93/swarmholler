import json
import subprocess
import unittest
import urllib.request as http
from pathlib import Path


@unittest.skipUnless(
    Path("swarmholler.db").exists(), "Build the book catalog for integration tests"
)
class Catalog(unittest.TestCase):
    def query(self, *args):
        return json.loads(
            subprocess.check_output(
                ["./swarmholler", "--json", "--catalog", "books", *args]
            )
        )

    def test_fields_and_hash(self):
        hits = self.query("-a", "Le Guin", "-t", "darkness")
        self.assertTrue(hits)
        for r in hits:
            self.assertIn("guin", r["author"].lower())
            self.assertIn("darkness", r["title"].lower())
        item = next(x for x in hits if x["md5"])
        self.assertIn(item, self.query(item["md5"].upper()))

    def test_prefix(self):
        self.assertTrue(self.query("-t", "cryptograph*"))
        self.assertEqual(self.query("--", "---"), [])

    def test_gutenberg(self):
        self.assertTrue(
            any(
                r["source_id"] == -1342
                for r in self.query("-a", "Austen", "-t", "pride prejudice")
            )
        )

    def test_browser_api(self):
        with subprocess.Popen(
            ["./swarmholler", "--serve", "--port", "0"],
            stdout=subprocess.PIPE,
            text=True,
        ) as p:
            try:
                base = p.stdout.readline().strip()

                def page(n):
                    with http.urlopen(base + "search?q=algebra&offset=" + str(n)) as r:
                        return json.load(r)

                self.assertEqual(len(page(0)), 41)
                self.assertEqual(page(0)[40], page(40)[0])
                with http.urlopen(base) as r:
                    self.assertIn("Swarmholler", r.read().decode())
            finally:
                p.terminate()


if __name__ == "__main__":
    unittest.main()
