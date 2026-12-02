"""Deterministic private MCP setup and additive identity boundaries."""
from copy import deepcopy
import unittest
import uuid

import private_mcp
from stack_config import STAGING, PRODUCTION


class Provider:
    def __init__(self, manifest, layout):
        self.realm, self.issuer = layout.realm, manifest['issuer']
        self.base = 'http://127.0.0.1:'+str(layout.ports['identity'])
        self.manifest, self.layout, self.clients, self.writes = manifest, layout, [], []

    def request(self, path, method='GET', body=None, **_):
        prefix = '/admin/realms/'+self.realm
        if method != 'GET':
            self.writes.append((path, method, deepcopy(body)))
            if path != prefix+'/clients' or method != 'POST':
                raise AssertionError('Only additive client registration is permitted')
            client=dict(deepcopy(body), id=str(uuid.uuid4()))
            # Keycloak normalizes this field to id.token.claim when omitted.
            for mapper in client.get('protocolMappers',[]):
                config=mapper['config']
                config.setdefault('userinfo.token.claim',config.get('id.token.claim','false'))
            self.clients.append(client)
            return None
        if path == prefix:
            return {'attributes': {'gtd_'+self.layout.environment+'_database': self.manifest['database_identity']}}
        if path.startswith('/realms/'):
            return {'issuer': self.issuer}
        if path == prefix+'/clients':
            return deepcopy(self.clients)
        return deepcopy(next(c for c in self.clients if path == prefix+'/clients/'+c['id']))


class PrivateMCP(unittest.TestCase):
    def setUp(self):
        self.layout = STAGING
        self.manifest = {'environment':'staging','realm':'gtd-staging', 'database_identity':str(uuid.uuid4()),
            'issuer':'https://auth-staging.example.invalid/realms/gtd-staging',
            'website':'https://tasks-staging.example.invalid/', 'private_mcp':True}

    def test_exact_native_client_and_resource(self):
        audience, client = private_mcp.definitions(self.manifest, self.layout)
        self.assertEqual(client['redirectUris'], ['http://127.0.0.1:27890/callback'])
        self.assertEqual(client['attributes'], {'pkce.code.challenge.method':'S256'})
        self.assertTrue(client['publicClient'])
        self.assertFalse(client['directAccessGrantsEnabled'])
        self.assertFalse(client['serviceAccountsEnabled'])
        self.assertFalse(client['implicitFlowEnabled'])
        self.assertEqual(audience['attributes']['resource_url'], self.manifest['website']+'mcp')
        self.assertEqual(client['protocolMappers'][1]['config']['included.client.audience'], audience['clientId'])
        self.assertEqual(client['protocolMappers'][0]['config']['userinfo.token.claim'],'true')
        self.assertEqual(client['protocolMappers'][1]['config']['userinfo.token.claim'],'false')
        self.assertEqual(private_mcp.client_ids(self.manifest,self.layout)[-1], 'gtd-staging-hermes')
        self.assertNotIn('gtd-staging-hermes',private_mcp.client_ids({},self.layout))

    def test_registration_is_additive_idempotent_and_recovers_interruption(self):
        admin = Provider(self.manifest, self.layout)
        existing = {'clientId':'gtd-staging-chatgpt','id':str(uuid.uuid4()),'enabled':True}
        admin.clients.append(deepcopy(existing))
        expected = private_mcp.configure_identity(admin,self.manifest,self.layout)
        self.assertEqual(len(admin.writes),2)
        self.assertEqual(private_mcp.configure_identity(admin,self.manifest,self.layout),expected)
        self.assertEqual(len(admin.writes),2)
        self.assertEqual(admin.clients[0],existing)
        admin.clients.pop()
        private_mcp.configure_identity(admin,self.manifest,self.layout)
        self.assertEqual(len(admin.writes),3)

    def test_drift_is_rejected_before_any_provider_write(self):
        admin = Provider(self.manifest, self.layout)
        private_mcp.configure_identity(admin,self.manifest,self.layout)
        for change in ({'redirectUris':['http://localhost:27890/callback']}, {'enabled':False},
                       {'optionalClientScopes':['email']}, {'attributes':{}}, {'protocolMappers':[]}):
            with self.subTest(change=change):
                previous = deepcopy(admin.clients)
                admin.clients[-1].update(change)
                count = len(admin.writes)
                with self.assertRaises(ValueError):
                    private_mcp.configure_identity(admin,self.manifest,self.layout)
                self.assertEqual(len(admin.writes),count)
                admin.clients = previous

    def test_foreign_environment_origin_or_identity_never_registers(self):
        admin = Provider(self.manifest, self.layout)
        for change in ({'environment':'production'}, {'realm':'gtd'},
                       {'database_identity':str(uuid.uuid4())}, {'website':'http://tasks-staging.example.invalid/'},
                       {'issuer':'https://other-staging.example.invalid/realms/gtd-staging'},
                       {'website':'https://tasks.example.invalid/'}, {'website':self.manifest['website']+'?bad=1'}):
            with self.subTest(change=change), self.assertRaises((ValueError,RuntimeError)):
                private_mcp.configure_identity(admin,{**self.manifest,**change},self.layout)
            self.assertEqual(admin.writes,[])
        with self.assertRaises(ValueError):
            private_mcp.definitions(self.manifest,PRODUCTION)

    def test_configuration_preserves_existing_ingresses_and_is_repeatable(self):
        app={'environment':'staging','issuer':self.manifest['issuer'],
             'database_identity':self.manifest['database_identity'],'chatgpt_resource':'https://chatgpt-staging.example.invalid/mcp',
             'website':{'origin':self.manifest['website'],'oauth_clients':['gtd-staging-website','gtd-staging-chatgpt','gtd-staging-claude']}}
        adapter={'environment':'staging','issuer':self.manifest['issuer'],'ingresses':[
            {'host':'mcp-staging.example.invalid','metadataOrigin':'https://mcp-staging.example.invalid','uiHost':'claude'}]}
        before = deepcopy((app, adapter))
        candidate = private_mcp.configuration(self.manifest,app,adapter,self.layout)
        self.assertEqual((app, adapter),before)
        self.assertEqual(private_mcp.configuration(self.manifest,*candidate,self.layout),candidate)
        self.assertEqual(candidate[0]['chatgpt_resource'],app['chatgpt_resource'])
        self.assertEqual(candidate[1]['ingresses'][:-1],adapter['ingresses'])
        self.assertEqual(candidate[1]['ingresses'][-1]['uiHost'],'none')
        candidate[1]['ingresses'][-1]['resource']='https://wrong-staging.example.invalid/mcp'
        with self.assertRaises(ValueError):
            private_mcp.configuration(self.manifest,*candidate,self.layout)


if __name__ == '__main__': unittest.main()
