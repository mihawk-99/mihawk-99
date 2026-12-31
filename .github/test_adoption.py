import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import adoption as a
import dashboard
import community


class AdoptionTests(unittest.TestCase):
    def count(self, *rows):
        return a.count_projects({"PS5_Vulkan", "PS5_RetroArch", "MiFTP"}, rows)

    def doc(self, text, path="README.md", name="other/project", key=1):
        return key, name, "a"*40, path, text

    def test_combined_evidence_counts_once_and_cites_source(self):
        hits = self.count(self.doc("# Credits\nThanks to mihawk-99"),
                          self.doc("# build\ngit clone https://github.com/mihawk-99/MiFTP.git","build.sh"),
                          self.doc("Built with PS5_Vulkan and PS5_RetroArch"))
        self.assertEqual(len(hits), 1)
        self.assertIn("build.sh#L2", a.report(hits))

    def test_forks_and_private(self):
        for excluded in ("isPrivate","isFork"):
            with patch.object(a,"graphql",return_value={"r0":{"isFork":False, "isPrivate":False, excluded:True}}):
                self.assertEqual(list(a.files({"other/project": {"README.md"}}, {})), [])

    def test_no_incidental_matches(self):
        self.assertFalse(self.count(self.doc("Thanks to mihawk-99",name="mihawk-99/example"),
                                    self.doc("Thanks to mihawk-99",name="abby/abby"),
                                    self.doc("Thanks to mihawk-990"),
                                    self.doc("PS5 Vulkan games"),
                                    self.doc("Built on https://github.com/unrelated/PS5_Vulkan"),
                                    self.doc("See also https://github.com/mihawk-99/PS5_Vulkan"),
                                    self.doc("https://github.com/mihawk-99/PS5_Vulkan")))

    def test_credit_and_dependency(self):
        hits = self.count(self.doc("**MiHawk-99**","docs/CREDITS.md"),
                          self.doc("Requires PS5_Vulkan",key=2,name="other/second"))
        self.assertEqual(len(hits), 2)
        self.assertEqual(len(a.report(hits).split("/blob/"))-1,2)

    def test_star_order(self):
        hits = self.count(self.doc("Thanks to Mihawk-99"),
                          self.doc("Requires PS5_Vulkan",key=2,name="other/second"))
        self.assertEqual([r["stars"] for r in a.ranked(hits, {"other/project":(1,""), "other/second":(5,"C")})], [5,1])

    def test_wait_for_rate_limit(self):
        fail = a.subprocess.CompletedProcess([],1,b"",b"try again in 9.15s (HTTP 429)")
        ok = a.subprocess.CompletedProcess([],0,b"{}",b"")
        with patch.object(a.subprocess, "run", side_effect=[fail,ok]), patch.object(a.time, "sleep") as sleep:
            self.assertEqual(a.gh("search/code"), {})
            self.assertGreater(sleep.call_args.args[0], 9.15)

    def test_all_downloads(self):
        repo = dict(name="unlisted", private=False, full_name="mihawk-99/unlisted",
                    stargazers_count=0, pushed_at="2026-01-01T00:00:00Z")
        assets = [dict(id=i,download_count=i) for i in range(1,33)]
        older = dict(id=1,draft=False,published_at="2026-01-01",assets=assets[:30])
        newer = dict(id=2,draft=False,prerelease=True,published_at="2026-02-01",assets=assets[30:])
        draft = dict(id=3,draft=True,published_at=None,assets=[dict(id=100,download_count=999)])
        with patch.object(dashboard, "api",side_effect=[[[older],[newer,draft]], [assets[:15],assets[15:30]]]):
            project = dashboard.project(repo)
        self.assertEqual(project["downloads"], sum(range(1,33)))
        self.assertEqual(project["releases"], 2)
        self.assertEqual(project["latest"]["id"], 2)

    def test_community_downloads(self):
        asset = {"id": "a", "downloadCount": 123}
        release = dict(isDraft=False, publishedAt="2026-10-01",
                       releaseAssets=dict(totalCount=2, nodes=[asset,asset]))
        draft = dict(isDraft=True, publishedAt=None)
        self.assertEqual(community.totals("other/repo",dict(totalCount=2,nodes=[draft,release])),(1,123))
        self.assertEqual(community.totals("other/repo",dict(totalCount=0,nodes=[])),(0,0))

    def test_community_pagination(self):
        nested = dict(isDraft=False, publishedAt="2026-10-01",
                      releaseAssets=dict(totalCount=4,nodes=[]))
        for count in (1,2):
            with patch.object(community, "all_assets", return_value=(1,24)) as fetch:
                self.assertEqual(community.totals("other/repo",dict(totalCount=count,nodes=[nested])), (1,24))
                fetch.assert_called_once_with("other/repo")

    def test_no_duplicate_or_self_count(self):
        for repos in (["other/repo", "Other/Repo"], ["mihawk-99/PS5_Vulkan"]):
            with self.assertRaises(ValueError):
                community.enrich([dict(repo=name) for name in repos])

    def test_community_rest(self):
        assets = [dict(id=i,download_count=1) for i in range(40)]
        old = dict(id=3,draft=False,published_at="2025-12-04",assets=assets[:30])
        new = dict(id=4,draft=False,published_at="2026-12-04",prerelease=True,assets=[dict(id=50,download_count=10)])
        with patch.object(community.adoption,'gh',side_effect=[[[old],[new]],[assets[:30],assets[30:]]]):
            self.assertEqual(community.all_assets("other/repo"), (2,50))

    def test_long_search_limit(self):
        fail = a.subprocess.CompletedProcess([],1,b"",b"try again in 731.9s (HTTP 429)")
        with patch.object(a.subprocess, "run", return_value=fail), patch.object(a.time, "sleep") as sleep:
            with self.assertRaises(a.CodeSearchLimited):
                a.gh("search/code")
            sleep.assert_not_called()

    def test_short_activity_and_full_stats_refresh_together(self):
        pushed = datetime(2026, 12, 31, tzinfo=timezone.utc)
        projects = [dict(name=name, repo=repo, stars=1, releases=0, downloads=0,
                         latest=None, pushed=pushed) for repo, name in dashboard.REPOS.items()]
        with TemporaryDirectory() as folder, patch.object(dashboard, "ROOT", Path(folder)):
            readme, _ = dashboard.render(projects, 12, pushed.date(), [])
            self.assertEqual(readme.count("<tr>"), 3)
            self.assertIn("12 games reported", readme)
            self.assertIn("STATS.md", readme)
            self.assertNotIn("Last push", readme)
            stats = (Path(folder) / "STATS.md").read_text()
            self.assertIn("Last push", stats)
            self.assertIn("Updated Dec 31, 2026", stats)
            for repo in dashboard.REPOS:
                self.assertIn(repo, stats)

    def test_no_empty_publish(self):
        with self.assertRaises(ValueError):
            a.report([])

    def test_incomplete_search(self):
        result = dict(repositoryCount=5, pageInfo={"hasNextPage":False}, nodes=[])
        with patch.object(a,"graphql",return_value={"search":result}):
            with self.assertRaises(RuntimeError):
                a.readme_search(["mihawk-99"])


if __name__ == "__main__":
    unittest.main()
