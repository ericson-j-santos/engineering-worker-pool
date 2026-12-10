import unittest
from scripts.workflow_review_shadow import classify

P = ".github/workflows/canary.yml"
A = b"name: Canary\non: pull_request\njobs:\n  test:\n    steps:\n      - name: Check ReqSys\n        run: pytest\n"
B = A.replace(b"Check ReqSys", b"Verify ReqSys")
def verdict(old=A, new=B, status="modified", path=P, allowed=(P,)):
    return classify([(path, status, old, new)], allowed)

class Cases(unittest.TestCase):
    def test_positive(self):
        self.assertEqual(verdict(), "metadata-only")
    def test_per_repo_allowlist(self):
        self.assertEqual(verdict(allowed=()), "manual")
    def test_unchanged(self):
        self.assertEqual(verdict(new=A), "manual")
    def test_rename(self):
        self.assertEqual(verdict(status="renamed"), "manual")
    def test_wrong_path(self):
        self.assertEqual(verdict(path="app.py", allowed=("app.py",)), "manual")
    def test_behavior_change(self):
        for new in (B+b"permissions: write-all\n", B.replace(b"run: pytest", b"run: deploy"),
                    B.replace(b"pull_request", b"push"), B.replace(b"name: Canary", b"name: Changed")):
            self.assertEqual(verdict(new=new), "manual")
    def test_ambiguous_yaml(self):
        for name in (b"true", b"x: y", b"${{ inputs.x }}", b">-", b"\"hello\""):
            self.assertEqual(verdict(new=B.replace(b"Verify ReqSys", name)), "manual")
    def test_indentation_change(self):
        self.assertEqual(verdict(new=B.replace(b"      - name", b"        - name")), "manual")
    def test_shell_text_is_not_a_step_name(self):
        old = A.replace(b"run: pytest", b"run: |\n          - name: Check ReqSys")
        new = old.replace(b"          - name: Check ReqSys", b"          - name: Changed")
        self.assertEqual(verdict(old=old, new=new), "manual")
    def test_duplicate_yaml_keys_and_aliases(self):
        for extra in (b"jobs: {}\n", b"env: &a {}\nextra: *a\n"):
            self.assertEqual(verdict(old=A+extra, new=B+extra), "manual")
    def test_duplicate_files(self):
        self.assertEqual(classify([(P,"modified",A,B)]*2,(P,)), "manual")
    def test_unknown_or_incomplete(self):
        self.assertEqual(classify([], (P,)), "manual")
        self.assertEqual(verdict(new=None), "manual")

    def test_unchanged_utf8_outside_step_name_is_allowed(self):
        old = A.replace(b'name: Canary', 'name: Canary · sample'.encode())
        new = old.replace(b'Check ReqSys', b'Verify ReqSys')
        self.assertEqual(verdict(old=old, new=new), 'metadata-only')
        self.assertEqual(verdict(old=old, new=new.replace('·'.encode(), '–'.encode())), 'manual')
        self.assertEqual(verdict(old=old, new=new.replace('·'.encode(), b'\xff')), 'manual')
        self.assertEqual(verdict(old=old, new=new.replace(b'Verify ReqSys', 'Verificação ReqSys'.encode())), 'manual')
