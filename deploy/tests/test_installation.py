import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("gtd_install", ROOT / "deploy/gtd.py")
gtd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gtd)


class Installation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="gtd-install-config-")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name).resolve()
        self.path = self.directory / "installation.toml"
        self.source = (
            (ROOT / "installation.example.toml")
            .read_text()
            .replace("/srv/gtd", str(self.directory / "state"))
        )
        self.path.write_text(self.source)

    def test_valid_configuration_and_new_admin(self):
        value, root, layout = gtd.config(self.path)
        self.assertEqual(value["admin_username"], "owner")
        self.assertEqual(layout.environment, "production")
        self.assertFalse(root.exists())

    def test_malformed_input_creates_no_state(self):
        changes = [
            ("production", "invalid"),
            ("/state", "/state with spaces"),
            ("owner", "../admin"),
            ("America/New_York", "Not/AZone"),
            (
                'integrations = ["chatgpt", "claude"]',
                'integrations = ["chatgpt", "chatgpt"]',
            ),
            ("tasks.example.com", "auth.example.com"),
            ("direct", "none"),
        ]
        for old, new in changes:
            with self.subTest(new=new):
                self.path.write_text(self.source.replace(old, new))
                with self.assertRaises((ValueError, KeyError)):
                    gtd.config(self.path)
                self.assertFalse((self.directory / "state").exists())

    def test_private_state_cannot_live_in_source(self):
        self.path.write_text(
            self.source.replace(str(self.directory / "state"), str(ROOT / "state"))
        )
        with self.assertRaises(ValueError):
            gtd.config(self.path)

    def test_prepare_is_private_pinned_and_refuses_replacement(self):
        value, root, layout = gtd.config(self.path)
        with (
            patch.object(gtd, "run", return_value="sha256:" + "a" * 64),
            patch.object(gtd.os, "getuid", return_value=1000),
            patch.object(gtd.os, "getgid", return_value=1000),
        ):
            gtd.initialize(value, root, layout)
            before = {
                str(p.relative_to(root)): p.read_bytes()
                for p in root.rglob("*")
                if p.is_file()
            }
            with self.assertRaises(ValueError):
                gtd.initialize(value, root, layout)
        self.assertEqual(
            before,
            {
                str(p.relative_to(root)): p.read_bytes()
                for p in root.rglob("*")
                if p.is_file()
            },
        )
        manifest = json.loads((root / "manifest.json").read_text())
        app = json.loads((root / "service/config.json").read_text())
        self.assertEqual(app["database_identity"], manifest["database_identity"])
        self.assertEqual(app["chatgpt_resource"], "https://chatgpt-mcp.example.com/mcp")
        self.assertFalse(manifest["application_enabled"])
        gtd.match_configuration(value, manifest)
        with self.assertRaises(ValueError):
            gtd.match_configuration(
                {**value, "auth_host": "changed.example.com"}, manifest
            )
        self.assertEqual(
            (root / "operator/backup.secret").stat().st_mode & 0o777, 0o600
        )
        with self.assertRaises(ValueError):
            gtd.read_manifest(root, "incorrect")

    def test_direct_edge_uses_peer_and_tunnel_requires_local_proxy(self):
        value, _, layout = gtd.config(self.path)
        value["chatgpt_ranges"] = ["192.0.2.0/24"]
        direct = gtd.ingress(value, layout)
        self.assertIn("remote_ip 192.0.2.0/24", direct)
        self.assertNotIn("trusted_proxies", direct)
        self.assertIn("respond @internal 404", direct)
        self.assertNotIn("/admin/", direct)
        tunnel = gtd.ingress({**value, "ingress": "tunnel"}, layout)
        self.assertIn("http://:20546 {\n    bind 127.0.0.1", tunnel)
        self.assertIn("trusted_proxies static 127.0.0.1/32", tunnel)
        self.assertIn("client_ip 192.0.2.0/24", tunnel)

    def test_cidr_rejects_expansion_and_unsafe_directives(self):
        for ranges in ('["0.0.0.1/0"]', '["192.0.2.0/24\\nadmin off"]'):
            self.path.write_text(
                self.source.replace("chatgpt_ranges = []", "chatgpt_ranges = " + ranges)
            )
            with self.assertRaises(ValueError):
                gtd.config(self.path)

    def test_private_mcp_is_optional_and_cannot_use_public_website_ingress(self):
        self.path.write_text(self.source.replace('enabled = false','enabled = true'))
        with self.assertRaises(ValueError):
            gtd.config(self.path)
        self.path.write_text(self.path.read_text().replace('ingress = "direct"','ingress = "tunnel"'))
        value, root, layout = gtd.config(self.path)
        gateway = gtd.ingress(value,layout)
        public, private = gateway.split('http://:20542',1)
        self.assertNotIn('tasks.example.com',public)
        self.assertIn('host tasks.example.com',private)
        self.assertIn('/.well-known/oauth-protected-resource/mcp',private)
        self.assertIn('reverse_proxy 127.0.0.1:20544',private)
        with (patch.object(gtd,'run',return_value='sha256:'+'a'*64),
              patch.object(gtd.os,'getuid',return_value=1000),patch.object(gtd.os,'getgid',return_value=1000)):
            gtd.initialize(value,root,layout)
        app = json.loads((root/'service/config.json').read_text())
        self.assertEqual(app['additional_mcp_resources'],['https://tasks.example.com/mcp'])
        self.assertEqual(app['website']['oauth_clients'][-1],'gtd-hermes')
        self.assertEqual(gtd.private_mcp.client_ids(json.loads((root/'manifest.json').read_text()),layout)[-1],'gtd-hermes')


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(
    __import__("os").environ.get("GTD_TEST_STAGING_CONFIG") == "1",
    "Disposable built gateway check",
)
class GatewayConfiguration(Installation):
    def test_generated_gateway_routes_validate(self):
        import os, subprocess

        value, root, layout = gtd.config(self.path)
        image = os.environ["GTD_TEST_STAGING_GATEWAY_IMAGE"]
        for mode, private in (("direct", False), ("tunnel", False), ("tunnel", True)):
            candidate = self.directory / ("Caddyfile-" + mode + str(private))
            candidate.write_text(gtd.ingress({**value, "ingress": mode, "private_mcp":{"enabled":private}}, layout))
            result = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--network",
                    "none",
                    "--read-only",
                    "--user",
                    str(os.getuid() or 1000) + ":" + str(os.getgid() or 1000),
                    "--cap-drop",
                    "ALL",
                    "--tmpfs",
                    "/data:mode=1777",
                    "--tmpfs",
                    "/tmp:mode=1777",
                    "--env",
                    "XDG_DATA_HOME=/data",
                    "--mount",
                    "type=bind,src="
                    + str(candidate)
                    + ",dst=/etc/caddy/Caddyfile,readonly",
                    image,
                    "caddy",
                    "adapt",
                    "--validate",
                    "--config",
                    "/etc/caddy/Caddyfile",
                ],
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode()[-1500:])
            config = json.loads(result.stdout)
            self.assertNotIn("admin/realms", json.dumps(config))
            if mode == "tunnel":
                listeners=[address for server in config['apps']['http']['servers'].values() for address in server['listen']]
                self.assertCountEqual(listeners,['127.0.0.1:20546']+(['127.0.0.1:20542'] if private else []))

    def test_private_hostname_routes_through_the_actual_gateway(self):
        import os, subprocess, uuid
        from staging_acceptance import NODE

        value, _, layout = gtd.config(self.path)
        candidate = self.directory/'Caddyfile-private-runtime'
        candidate.write_text(gtd.ingress({**value,'ingress':'tunnel','private_mcp':{'enabled':True}},layout))
        name='gtd-private-gateway-fixture-'+uuid.uuid4().hex
        backend, edge = name+'-backend', name+'-edge'
        def docker(*args, check=True):
            return subprocess.run(['docker',*args],capture_output=True,text=True,check=check,timeout=45)
        stub="""const http=require('node:http');for(const port of [20541,20543,20544])http.createServer((req,res)=>{res.setHeader('Content-Type','application/json');if(req.url.startsWith('/assets/'))res.setHeader('Cache-Control','public, max-age=31536000, immutable');res.end(JSON.stringify({port,path:req.url}));}).listen(port,'127.0.0.1');"""
        probe=r"""
const http=require('node:http');
function request(port,host,path){return new Promise((resolve,reject)=>{
 const req=http.request({host:'127.0.0.1',port,path,headers:{Host:host}},res=>{
  let text='';res.on('data',chunk=>text+=chunk);res.on('end',()=>{
   let body;try{body=JSON.parse(text)}catch{};resolve({status:res.statusCode,body,cache:res.headers['cache-control']});
  });
 });req.setTimeout(2000,()=>req.destroy(Error('Fixture request timeout')));req.on('error',reject);req.end();
});}
(async()=>{
 const deadline=Date.now()+15000;
 while(true){try{await request(20542,'tasks.example.com','/');break}catch(error){if(Date.now()>deadline)throw error;await new Promise(r=>setTimeout(r,50));}}
 const cases=[[20542,'tasks.example.com','/'],[20542,'tasks.example.com','/mcp'],
  [20542,'tasks.example.com','/.well-known/oauth-protected-resource/mcp'],[20542,'tasks.example.com','/internal/profile'],
  [20546,'tasks.example.com','/mcp'],[20546,'chatgpt-mcp.example.com','/mcp'],
  [20546,'mcp.example.com','/.well-known/oauth-protected-resource/mcp'],
  [20546,'auth.example.com','/.well-known/oauth-authorization-server/realms/gtd'],
  [20542,'tasks.example.com','/assets/style.css']];
 const results=[];for(const args of cases)results.push(await request(...args));
 process.stdout.write(JSON.stringify(results));
})().catch(()=>{process.exitCode=1});
"""
        try:
            docker('run','-d','--pull','never','--name',backend,'--network','none','--read-only',
                   '--memory','128m','--cpus','1','--pids-limit','64',NODE,'node','-e',stub)
            docker('run','-d','--pull','never','--name',edge,'--network','container:'+backend,'--read-only',
                   '--cap-drop','ALL','--memory','64m','--cpus','1','--pids-limit','64','--tmpfs','/tmp:mode=1777',
                   '--mount','type=bind,src='+str(candidate)+',dst=/etc/caddy/Caddyfile,readonly',
                   os.environ['GTD_TEST_STAGING_GATEWAY_IMAGE'],'caddy','run','--config','/etc/caddy/Caddyfile','--adapter','caddyfile')
            results=json.loads(docker('exec',backend,'node','-e',probe).stdout)
            self.assertEqual([r['status'] for r in results],[200,200,200,404,404,200,200,200,200])
            self.assertEqual([results[i]['body']['port'] for i in (0,1,2,5,6,7)],[20541,20544,20544,20544,20544,20543])
            self.assertEqual(results[7]['body']['path'],'/realms/gtd/.well-known/openid-configuration')
            self.assertEqual(results[8]['cache'],'public, max-age=31536000, immutable')
        finally:
            docker('rm','--force',edge,check=False)
            docker('rm','--force',backend,check=False)
