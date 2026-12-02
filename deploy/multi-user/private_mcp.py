"""Optional tools-only MCP on the private website origin.

These helpers neither open listeners nor start services. Existing installations
must hold their activation lock, retain configuration, and stop affected services
before installing the returned configuration. Provider changes are additive and
bound to the deployment's immutable database identity.
"""
from copy import deepcopy
import uuid
from urllib.parse import urlsplit

from stack_config import hostname, require_layout

CALLBACK = 'http://127.0.0.1:27890/callback'


def resource(manifest, layout):
    require_layout(layout)
    if manifest.get('environment') != layout.environment or manifest.get('realm') != layout.realm:
        raise ValueError('Private MCP environment differs from the deployment')
    uuid.UUID(manifest['database_identity'])
    website = urlsplit(manifest['website'])
    issuer = urlsplit(manifest['issuer'])
    for value in (website, issuer):
        if (value.scheme != 'https' or value.username or value.password or value.port
                or value.query or value.fragment):
            raise ValueError('Private MCP requires canonical HTTPS origins')
        hostname(value.hostname, layout)
    if (manifest['website'] != 'https://'+website.hostname+'/'
            or manifest['issuer'] != 'https://'+issuer.hostname+'/realms/'+layout.realm
            or website.hostname == issuer.hostname):
        raise ValueError('Private MCP website or issuer differs')
    return manifest['website']+'mcp'


def client_ids(manifest, layout):
    roles = ['website', 'chatgpt', 'claude']
    if manifest.get('private_mcp') is True:
        roles.append('hermes')
    return tuple(layout.client_id(role) for role in roles)


def definitions(manifest, layout):
    target = resource(manifest, layout)
    client = layout.client_id('hermes')
    audience = client+'-resource'
    return [
        {'clientId': audience, 'enabled': True, 'protocol': 'openid-connect',
         'bearerOnly': True, 'attributes': {'resource_url': target}},
        {'clientId': client, 'enabled': True, 'protocol': 'openid-connect',
         'publicClient': True, 'standardFlowEnabled': True,
         'directAccessGrantsEnabled': False, 'implicitFlowEnabled': False,
         'serviceAccountsEnabled': False, 'redirectUris': [CALLBACK],
         'attributes': {'pkce.code.challenge.method': 'S256'},
         'defaultClientScopes': ['basic', 'profile', 'roles'],
         'optionalClientScopes': ['gtd:access', 'offline_access'],
         'protocolMappers': [
             {'name': 'gtd-generation', 'protocol': 'openid-connect',
              'protocolMapper': 'oidc-usermodel-attribute-mapper',
              'config': {'user.attribute': 'gtd_generation', 'claim.name': 'gtd_generation',
                         'jsonType.label': 'String', 'access.token.claim': 'true',
                         'id.token.claim': 'true', 'userinfo.token.claim': 'true', 'multivalued': 'false'}},
             {'name': 'gtd-resource', 'protocol': 'openid-connect',
              'protocolMapper': 'oidc-audience-mapper',
              'config': {'included.client.audience': audience,
                         'access.token.claim': 'true', 'id.token.claim': 'false', 'userinfo.token.claim': 'false'}},
         ]},
    ]


def _matches(actual, expected):
    for key, value in expected.items():
        observed = actual.get(key)
        if key == 'attributes':
            if any(observed is None or observed.get(k) != v for k, v in value.items()):
                return False
        elif key in ('defaultClientScopes', 'optionalClientScopes'):
            if set(observed or []) != set(value):
                return False
        elif key == 'protocolMappers':
            observed = observed or []
            if len(observed) != len(value):
                return False
            for mapper in value:
                matches = [m for m in observed if m.get('name') == mapper['name']]
                if len(matches) != 1 or not _matches(matches[0], mapper):
                    return False
        elif observed != value:
            return False
    return True


def configure_identity(admin, manifest, layout):
    """Register only Hermes; never rewrite existing clients or realm policy."""
    wanted = definitions(manifest, layout)
    if (admin.realm != layout.realm or admin.issuer != manifest['issuer']
            or admin.base != 'http://127.0.0.1:'+str(layout.ports['identity'])):
        raise ValueError('Private MCP provider transport differs')
    prefix = '/admin/realms/'+layout.realm
    realm = admin.request(prefix)
    if realm.get('attributes', {}).get('gtd_'+layout.environment+'_database') != manifest['database_identity']:
        raise ValueError('Private MCP provider database identity differs')
    metadata = admin.request('/realms/'+layout.realm+'/.well-known/openid-configuration', authenticated=False)
    if metadata.get('issuer') != manifest['issuer']:
        raise ValueError('Private MCP provider issuer differs')
    observed = admin.request(prefix+'/clients')
    # Check every existing registration before creating either missing client.
    for definition in wanted:
        matches = [c for c in observed if c.get('clientId') == definition['clientId']]
        if len(matches) > 1 or (matches and not _matches(admin.request(prefix+'/clients/'+matches[0]['id']), definition)):
            raise ValueError('Private MCP client configuration drifted')
    for definition in wanted:
        if not any(c.get('clientId') == definition['clientId'] for c in observed):
            admin.request(prefix+'/clients', 'POST', definition)
    observed = admin.request(prefix+'/clients')
    for definition in wanted:
        matches = [c for c in observed if c.get('clientId') == definition['clientId']]
        if len(matches) != 1 or not _matches(admin.request(prefix+'/clients/'+matches[0]['id']), definition):
            raise RuntimeError('Private MCP registration was not confirmed')
    return {'clients': [c['clientId'] for c in wanted], 'accounts_created': 0}


def configuration(manifest, app, adapter, layout):
    """Prepare additive, repeatable app/adapter configuration without writing it."""
    target = resource(manifest, layout)
    origin = manifest['website'][:-1]
    if (app.get('database_identity') != manifest['database_identity']
            or any(config.get('environment') != layout.environment or config.get('issuer') != manifest['issuer']
                   for config in (app, adapter))
            or app.get('website', {}).get('origin') != manifest['website']):
        raise ValueError('Private MCP application identity differs')
    app, adapter = deepcopy(app), deepcopy(adapter)
    resources = app.setdefault('additional_mcp_resources', [])
    if target not in resources:
        resources.append(target)
    if len(set(resources)) != len(resources) or len(resources) > 8:
        raise ValueError('Ambiguous or excessive MCP resources')
    client = layout.client_id('hermes')
    clients = app['website']['oauth_clients']
    if client not in clients:
        clients.append(client)
    ingress = {'host': urlsplit(origin).netloc, 'metadataOrigin': origin, 'resource': target, 'uiHost': 'none'}
    current = [i for i in adapter['ingresses'] if i.get('host') == ingress['host']]
    if len(current) > 1 or (current and current[0] != ingress):
        raise ValueError('Private MCP ingress configuration drifted')
    if not current:
        adapter['ingresses'].append(ingress)
    return app, adapter


def routes(adapter_port):
    if type(adapter_port) is not int or not 1 <= adapter_port <= 65535:
        raise ValueError('Invalid private adapter port')
    return f'''        @private_mcp path /mcp /.well-known/oauth-protected-resource /.well-known/oauth-protected-resource/mcp
        handle @private_mcp {{
            reverse_proxy 127.0.0.1:{adapter_port}
        }}
'''


def gateway(website, layout):
    require_layout(layout)
    parsed = urlsplit(website)
    host = hostname(parsed.hostname, layout)
    if website != 'https://'+host+'/':
        raise ValueError('Private website must be a canonical HTTPS origin')
    # An IP in the site address adds an implicit Host matcher. Bind the listener
    # separately so the configured website hostname can reach the explicit routes.
    return f'''http://:{layout.ports['website']} {{
    bind 127.0.0.1
    header Cache-Control "no-store"
    header X-Content-Type-Options "nosniff"
    request_body {{
        max_size 4MB
    }}
    @website host {host}
    handle @website {{
{routes(layout.ports['adapter'])}        @internal path /internal /internal/*
        handle @internal {{
            respond 404
        }}
        handle {{
            reverse_proxy 127.0.0.1:{layout.ports['service']}
        }}
    }}
    respond 404
}}
'''
