"""No root, network, system services, keys or devices involved."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops import common as c, observe as o, upgrade as u


def snapshot():
    return dict(network="testnet", chain_id=10143, generated_at_ts=1000, published_at_ts=1010,
                validators=[dict(id=1, validator_info={"vdp":True}, staking={
                    "in_consensus":False, "commission":"150000000000000000"},
                    metrics={}, rotation={}, compliance={"status":"green","reasons":[]})], count=1)


class Readings(unittest.TestCase):
    def test_installer_definitions_unique(self):
        import re
        src=(Path(__file__).resolve().parents[1]/"validator-setup/monad-validator-setup").read_text()
        definitions=re.findall(r"^([a-zA-Z_]+)\(\) [({]",src,re.M)
        self.assertEqual(len(definitions),len(set(definitions)))
        self.assertNotIn("systemctl restart monad-bft",src)
        self.assertNotIn("step_otelcol_install",src)

    def test_two_timestamp_formats(self):
        d = snapshot()
        for _ in range(2):
            r = o.registry(d, "testnet", 1, 1020)
            self.assertIsNone(r["foundation_delegation"])
            self.assertIsNone(r["in_sync"])
            self.assertFalse(r["consensus"])
            self.assertTrue(r["commission_within_15_pct"])
            if "generated_at_ts" in d:
                d["fetched_at_epoch"]=d.pop("generated_at_ts")
                d["published_at_epoch"]=d.pop("published_at_ts")

    def test_malformed(self):
        for overrides in [dict(chain_id=143),dict(network="mainnet"),dict(count=0),
                          dict(published_at_ts=1300),dict(fetched_at_epoch=980,published_at_epoch=1010)]:
            with self.assertRaises(ValueError):
                o.registry(dict(snapshot(), **overrides), "testnet", 1, 1020)

    def test_fee_limit_exact(self):
        d = snapshot()
        d["validators"][0]["staking"]["commission"]="150000000000000001"
        self.assertFalse(o.registry(d,"testnet",1,1020)["commission_within_15_pct"])

    def test_stale_or_missing(self):
        with self.assertRaises(ValueError):
            o.registry(snapshot(),"testnet",1,2300)
        with self.assertRaises(ValueError):
            o.registry(snapshot(),"testnet",2,1040)

    def test_duplicate(self):
        d = snapshot()
        d["validators"] *= 2
        d["count"]=2
        with self.assertRaises(ValueError):
            o.registry(d,"testnet",1,1040)

    def test_counter_coverage(self):
        self.assertEqual(o.delta([(0,1),(30,5),(60,7)],0,60),6)
        for values in [[], [(0,10),(30,1)], [(0,1),(60,3)], [(0,1)], [(0,1),(0,1)]]:
            self.assertIsNone(o.delta(values,0,60))
        with self.assertRaises(ValueError):
            o.delta([(0,1),(40,"NaN")],0,60)

    def test_no_fabricated_samples(self):
        obs = o.gauges('monad_peer_disc_num_peers{label="a b"} 0 12345')
        self.assertEqual(obs["discovered_peers"],0)
        self.assertIsNone(obs["live_sessions"])
        with patch.object(o,"document",return_value={"status":"success","data":{"resultType":"matrix","result":[]}}):
            self.assertTrue(all(v is None for v in o.window(o.DROPS,300,300).values()))

    def test_rpc_error(self):
        for msg in ('{"id":2,"result":"0x8f"}','{"id":1,"error":{},"result":"0x1"}','{"id":1,"result":"1"}'):
            with patch.object(c,"read",return_value=msg), self.assertRaises(ValueError):
                c.quantity("eth_chainId")


class Upgrade(unittest.TestCase):
    def setUp(self):
        ctx=tempfile.TemporaryDirectory()
        self.addCleanup(ctx.cleanup)
        self.folder=Path(ctx.name)
        self.config=self.folder/"node.toml"
        self.config.write_text('network_name = "testnet"\n')
        self.enterContext(patch.object(u,"CONFIG",str(self.config)))
        self.enterContext(patch.object(u,"generation",return_value={"boot": "original"}))
        self.old={"monad":"0.17.0","monad-services":"0.1.0"}
        self.new={"monad":"0.17.1","monad-services":"0.1.1"}
        self.record=dict(installed=self.old,recommended=self.new,config_hash=u.digest(self.config),
                         generation={"boot": "original"},before=[],after=[],phase="pending")
        for label in ("before","after"):
            file=self.folder/label
            file.write_text(label)
            self.record[label].append(dict(path=label,sha256=u.digest(file)))
        self.calls=[]
        self.running=False
        self.installed=self.old
        self.fail=False
        def command(*args,**kwargs):
            if args[0]=="systemctl":
                return "active" if self.running else "inactive"
            if args[0]=="dpkg":
                name=Path(args[-1]).name
                self.calls.append(name)
                if name=="after" and self.fail:
                    raise ValueError("simulated package failure")
                self.installed=self.new if name=="after" else self.old
            elif args[0]!="apt-mark":
                raise AssertionError(args[0])
        self.enterContext(patch.object(u,"run",side_effect=command))
        self.enterContext(patch.object(u,"versions",side_effect=lambda:self.installed))

    def test_apply_and_rollback(self):
        u.transact(self.folder,self.record)
        self.assertEqual(self.installed,self.new)
        u.rollback(self.folder,self.record)
        self.assertEqual(self.calls,["after","before"])
        self.assertEqual(self.installed,self.old)
        self.assertEqual(json.loads((self.folder/"state.json").read_text())["phase"],"rolled_back")
        with self.assertRaises(ValueError):
            u.rollback(self.folder,self.record)

    def test_failed_install_reverts(self):
        self.fail=True
        with self.assertRaisesRegex(ValueError,"restored"):
            u.transact(self.folder,self.record)
        self.assertEqual(self.calls,["after","before"])

    def test_active_service_blocks_writes(self):
        self.running=True
        with self.assertRaises(ValueError):
            u.transact(self.folder,self.record)
        self.assertEqual(self.calls,[])

    def test_after_start_rejects_rollback(self):
        self.record["generation"]={"boot": "changed"}
        with self.assertRaises(ValueError):
            u.rollback(self.folder,self.record)
        self.assertFalse(self.calls)

    def test_rollback_detects_config_drift(self):
        self.installed=self.new
        self.config.write_text("different")
        with self.assertRaises(ValueError):
            u.rollback(self.folder,self.record)
        self.assertFalse(self.calls)

    def test_rollback_detects_bad_package(self):
        self.installed=self.new
        (self.folder/"before").write_text("tampered")
        with self.assertRaises(ValueError):
            u.rollback(self.folder,self.record)
        self.assertFalse(self.calls)

    def test_config_network_and_release(self):
        u.config_ok(self.config,"testnet")
        with self.assertRaises(ValueError):
            u.config_ok(self.config,"mainnet")
        self.config.write_text('network_name="testnet"\ndeterministic_raptorcast_rollout=false')
        with self.assertRaises(ValueError):
            u.config_ok(self.config,"testnet")


class Preflight(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cfg = self.root / "node.toml"
        self.cfg.write_text('network_name="testnet"')
        self.old = dict(zip(u.PACKAGES, ["0.17.0", "0.1.0"]))
        self.new = dict(zip(u.PACKAGES, ["0.17.1", "0.1.1"]))
        self.args = SimpleNamespace(apply=False, rollback=None, release_dir=self.root, network="testnet",
                                    approved="0.17.1,0.1.1", prepare=False, prepared=None)
        def mock(name, **kw):
            return self.enterContext(patch.object(u, name, **kw))
        self.enterContext(patch.object(u, "CONFIG", str(self.cfg)))
        self.enterContext(patch.object(u, "STATE", self.root))
        self.enterContext(patch.object(u.shutil, "disk_usage", return_value=SimpleNamespace(free=4*1024**3)))
        mock("versions", return_value=self.old)
        mock("targets", return_value=self.new)
        self.verify = mock("verify", return_value={"number":"22", "sha256":"demo"})
        self.run = mock("run", return_value="")
        self.hash = mock("package_hash", side_effect=lambda p, v: u.hashlib.sha256((p+v).encode()).hexdigest())
        self.stopped = mock("stopped", side_effect=AssertionError("check must allow live services"))
        self.install = mock("install", side_effect=AssertionError("unexpected install"))
        self.stage = mock("stage", side_effect=self.fake_package)

    def fake_package(self, pkg, version, folder):
        path = folder / f"{pkg}={version}.deb"
        path.write_bytes((pkg+version).encode())
        return {"path": path.name, "sha256": u.digest(path)}

    def test_preflight_does_not_install(self):
        result = u.upgrade(self.args)
        self.assertFalse(result["ready_to_stop"])
        self.assertEqual(result["blockers"], [])
        self.assertEqual(result["changes"], list(u.PACKAGES))
        self.verify.assert_called_once_with(self.root, "testnet", self.new)
        self.assertEqual(self.hash.call_count, 4)
        self.stage.assert_not_called()

    def test_already_current_and_partial(self):
        self.old["monad"] = self.new["monad"]
        self.assertEqual(u.upgrade(self.args)["changes"], ["monad-services"])
        self.old.update(self.new)
        result = u.upgrade(self.args)
        self.assertFalse(result["ready_to_stop"])
        self.assertEqual(result["changes"], [])

    def test_blockers_and_missing_packages(self):
        self.hash.side_effect = ValueError("unavailable")
        self.run.side_effect = lambda *cmd: "incomplete" if cmd[0] == "dpkg" and cmd[1] == "--audit" else ""
        r = u.upgrade(self.args)
        self.assertEqual(len(r["blockers"]), 5)
        self.assertIn("installed monad=", r["blockers"][1])
        self.assertIn("recommended monad-services=", r["blockers"][-1])
        self.stage.assert_not_called()

    def test_signed_pair_and_explicit_mode(self):
        self.args.approved = "0.17.1,0.1.0"
        with self.assertRaisesRegex(ValueError, "approved"):
            u.upgrade(self.args)
        self.args.prepare = True
        self.args.release_dir = None
        with self.assertRaisesRegex(ValueError, "release-dir"):
            u.upgrade(self.args)
        self.args.prepared = "run-0"
        with self.assertRaisesRegex(ValueError, "only valid"):
            u.upgrade(self.args)

    def test_prepare_and_detect_changed_files(self):
        current = u.preflight(self.args, "testnet")
        folder = u.stage_pair(current.copy())
        record = json.loads((folder / "state.json").read_text())
        u.validate_prepared(folder, record, current)
        self.assertEqual(self.stage.call_count, 4)
        for key in ("before", "after"):
            path = folder / record[key][0]["path"]
            original = path.read_bytes()
            path.write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "package changed"):
                u.validate_prepared(folder, record, current)
            path.write_bytes(original)
        for field in ("release", "network", "installed", "recommended", "changes"):
            with self.assertRaisesRegex(ValueError, field):
                u.validate_prepared(folder, record, {**current,field:None})
        self.cfg.write_text('network_name="mainnet"')
        with self.assertRaisesRegex(ValueError, "configuration"):
            u.validate_prepared(folder, record, current)

    def test_partial_staging_removed(self):
        self.stage.side_effect = [dict(path="temp"), OSError("no disk")]
        with self.assertRaises(OSError):
            u.stage_pair(u.preflight(self.args, "testnet"))
        self.assertFalse(list(self.root.glob("run-*")))

    def test_invalid_preparation(self):
        for run in ("", "run-../foo", "/tmp/run-x", "run-123/../run-a"):
            with self.assertRaisesRegex(ValueError, "run ID"):
                u.saved(run)
        with self.assertRaisesRegex(ValueError, "already used"):
            u.validate_prepared(None, {"phase":"pending"}, {})

    def test_documented_steps(self):
        import re
        import shlex
        src=(Path(__file__).resolve().parents[1]/"docs/UPGRADES.md").read_text()
        blocks=re.findall(r"`{3}bash\n(.*?)`{3}", src, re.S)
        self.assertEqual(len(blocks), 4)
        for name, block in zip(("check","prepare","apply","rollback"),blocks):
            args = shlex.split(block.replace(chr(92)+"\n"," "))
            self.assertIn("--"+name,args)
            if name!="rollback":
                self.assertIn("--release-dir",args)
                self.assertIn("--approved",args)
            if name=="apply":
                self.assertIn("--prepared",args)



if __name__=="__main__":
    unittest.main()
