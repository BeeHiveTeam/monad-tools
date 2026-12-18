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


if __name__=="__main__":
    unittest.main()
