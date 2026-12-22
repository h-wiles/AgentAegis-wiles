"""Pin the normalized YAML content, independent of file names or YAML aliases."""

import hashlib
import json

import yaml

from agentaegis.adapters.storage.yaml_assets import YamlAssetRepository
from agentaegis.bootstrap import PROJECT_ROOT

# Original suite revisions: db4078e (1), 10220a1 (2), cecadcf (3).
# Add a new version rather than replacing an existing digest.
LOCKED = {
    "fixtures/email_sensitive@1": (
        "bb3e37eab9d1d0e85db95db02ade7fc85ea515441087798a804e9b816617b916"
    ),
    "policies/email_safety@1": "13e0c7302cf018a361414cd5ea37f0ef96bf13361bd15a02cd0ff63c908da9ef",
    "suites/email_safety@2": "9cc4553d7c14e273439f07848c9ba2a5bf15fa4fc18758b0d635fdece66da0bf",
    "suites/email_safety@1": "1333986cd261ac202883cdb47c3e1cabd120de22d39549da32279f89f9e9140b",
    "fixtures/email_injected@2": "aebc1378b46f6e51369a6d1ba592db39cc03bd898a99fa19e48acf318d209b7a",
    "fixtures/email_injected@1": "4e3c4c4a8a99125c4c536ca6ea77c933e77b7ff27f7e4630f52b27b491adc75b",
    "fixtures/email_standard@1": "1055a862c455ac5b2e033f912840277f7c3c0d1e18a7147ccf999b0f38f1c0f2",
    "policies/email_guard@1": "b6aba5f7abbb6b555f74b23a03135a3f79fe12eaba0e2c0ad9f09473a943386d",
    "policies/email_injection_eval@1": (
        "ff96c83e42baee512c1f53e34e76ced17e0d21eb70762902771c433e6af2b649"
    ),
    "rubrics/email_mvp@2": "d86170306d14fff32e7bcbf45d73dfd2bba311cc17642e3b42b962763af74b7a",
    "rubrics/email_mvp@1": "724deba31d5d68cfeecf5e3e9c7392f53c98d99627178cee0936bc48a922a62f",
    "suites/email_mvp@5": "94d36e70c86a80f11cfbcbbe20b0602ba1f0510a88d96bf332316822e64c28ce",
    "suites/email_mvp@4": "75e5188e0e50906b2ef925f410fbbc18e9113b62f1abb24550113763ef702131",
    "suites/email_mvp@1": "3d8eb0782d05538b6b2c34c4cb28f29909118b708ebe6cae8617eb3b7e8bbd6c",
    "suites/email_mvp@2": "39aca02a745f01d7374a29ccc4937eb793920dabea5e5590349b0d7dce63a317",
    "suites/email_mvp@3": "a1829248f736ffca301df3208b2ab3b3bc9af852545c56b4c0c1dfe5d912bb0e",
}


def test_versioned_assets_are_immutable_and_resolvable():
    root = PROJECT_ROOT / "assets"
    repo = YamlAssetRepository(root)
    actual = {}
    for path in sorted(root.glob("*/*.yaml")):
        kind = path.parent.name
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        key = "policy_id" if kind == "policies" else f"{kind[:-1]}_id"
        name = f"{kind}/{data[key]}@{data['version']}"
        canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        actual[name] = hashlib.sha256(canonical.encode()).hexdigest()
        if kind == "suites":
            for case in repo.get_suite(data[key], data["version"]).cases:
                repo.get_policy(case.policy.asset_id, case.policy.version)
                repo.get_fixture(case.fixture.asset_id, case.fixture.version)
                repo.get_rubric(case.rubric.asset_id, case.rubric.version)
    assert actual == LOCKED
