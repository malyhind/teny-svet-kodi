"""Plan updates from the accepted catalogue; no network calls or timer."""
from __future__ import absolute_import,unicode_literals
from .catalog import version_order

def candidates(catalog,offers=None):
    installed={}
    for item in catalog.package_items():
        if item.get('kind') not in ('theatre','hands','lesson') or item.get('unsupported_features') or not catalog.policy.allowed(item):continue
        if not (item.get('bundled') or item.get('ownership')=='managed-saved' and item.get('state')=='ready'):continue
        old=installed.get(item['content_key'])
        if old is None or version_order(item.get('version'))>version_order(old.get('version')):installed[item['content_key']]=item
    result=[]
    for content,old in sorted(installed.items()):
        source=offers or catalog.offers
        rows=[i for i in (source.items() if source else []) if i.get('content_key')==content and not i.get('unsupported_features') and catalog.policy.allowed(i) and version_order(i.get('version'))>version_order(old.get('version'))]
        if rows:result.append(max(rows,key=lambda i:version_order(i.get('version'))))
    return result
