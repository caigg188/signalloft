import { I, api, flag, h, nodeFor, readable, regionGroups } from './ui.js';
import { identityIcon } from './brands.js';

const policies = new Map([
  ['节点选择', 'select'], ['故障转移', 'fallback'],
  ['AI / Google', 'spark'], ['AI', 'spark'], ['Google', 'google'],
  ['通讯 / 社交', 'msg'], ['流媒体', 'film'],
  ['开发 / 技术', 'code'], ['Apple', 'apple'], ['其他地区', 'globe'],
  ['DIRECT', 'exit'], ['REJECT', 'shield'],
]);

export function groupIcon(name, size = 17) {
  const label = readable(name);
  if (regionGroups.has(label)) return flag(regionGroups.get(label));
  if (label.endsWith('自动选择')) return I('zap', size);
  return I(policies.get(label) || 'routes', size);
}

const systemIcons = new Map([
  ['helpd', 'question'], ['com.apple.webkit.networking', 'globe'],
  ['nsurlsessiond', 'download'], ['softwareupdated', 'refresh'], ['storedownloadd', 'download'],
  ['apsd', 'bell'], ['cloudd', 'upload'], ['bird', 'folder'], ['trustd', 'shield'],
  ['mdnsresponder', 'network'], ['networkserviceproxy', 'network'], ['timed', 'clock'],
  ['passwordbreachagent', 'shield'], ['transparencyd', 'shield'], ['webprivacyd', 'shield'],
  ['adprivacyd', 'shield'], ['com.apple.safari.safebrowsing.s', 'shield'],
  ['akd', 'key'], ['authenticationservicesagent', 'key'], ['appleidsettings', 'key'],
  ['accountsd', 'person'], ['appleaccountd', 'person'], ['amsaccountsd', 'person'],
  ['appstoreagent', 'download'], ['managedappdistributionagent', 'download'], ['storekitagent', 'box'],
  ['betaenrollmentagent', 'refresh'], ['softwareupdatenotificationmanag', 'refresh'],
  ['com.apple.geod', 'pin'], ['findmylocateagent', 'pin'], ['searchpartyuseragent', 'search'],
  ['parsecd', 'search'], ['tipsd', 'info'], ['sharingd', 'network'], ['identityservicesd', 'msg'],
  ['imtransferagent', 'msg'], ['icloudnotificationagent', 'bell'], ['remindd', 'bell'],
  ['addressbooksourcesync', 'person'], ['familycircled', 'person'], ['homed', 'home'],
  ['cloudphotod', 'upload'], ['mstreamd', 'upload'], ['itunescloudd', 'upload'],
  ['com.apple.icloudhelper', 'upload'], ['icloudwebd', 'globe'], ['com.apple.safariplatformsupport', 'globe'],
  ['amplibraryagent', 'folder'], ['ampartworkagent', 'folder'], ['amsondevicestoraged', 'db'],
  ['wallpaperaerialsextension', 'monitor'], ['photoanalysisd', 'eye'],
]);

// The browser keeps only a small working set. Replacing the map also invalidates
// batches in flight when the user changes settings or clears usage history.
let thumbnails = new Map();
export function clearAppIcons() {
  thumbnails = new Map();
}

function eligible(name) {
  return typeof name === 'string' && /^[\p{L}\p{N}_ .()+-]{1,96}$/u.test(name) &&
    !/^(unknown|helper|electron|system|null)$/i.test(name);
}

export async function loadAppIcons(rows, query) {
  const cache = thumbnails;
  const names = rows.map(r => r.name).filter(eligible);
  const now = Date.now();
  if (!names.some(name => !(cache.get(name)?.until > now))) return;
  const params = new URLSearchParams(query);
  params.delete('by');
  try {
    const { icons } = await api('usage/app-icons?' + params, undefined, 6000);
    if (cache !== thumbnails) return;
    for (const name of names) {
      const value = Object.hasOwn(icons, name) && icons[name];
      const png = typeof value === 'string' && value.length <= 65536 && /^iVBORw0KGgo[A-Za-z0-9+/]+=*$/.test(value);
      cache.set(name, { src: png ? 'data:image/png;base64,' + value : '', until: now + (png ? 300000 : 60000) });
    }
    while (cache.size > 128) cache.delete(cache.keys().next().value);
    // Preserve focus, scroll, the active dialog and the original process names.
    for (const el of document.querySelectorAll('.usage [data-mac-app]')) {
      const name = el.dataset.macApp;
      if (names.includes(name)) el.outerHTML = logo('app', name);
    }
  } catch {
    // Local artwork is optional. The built-in icon is already visible.
  }
}

export function logo(dim, name) {
  if (dim === 'node') {
    const node = nodeFor(name);
    if (node) return flag(node.country);
  }
  let attr = '';
  if (dim === 'app' && eligible(name)) {
    const system = systemIcons.get(name.toLowerCase());
    if (system) return `<span class="symbol" data-service="${system}">${I(system, 18)}</span>`;
    attr = ' data-mac-app="' + h(name) + '"';
    const src = thumbnails.get(name)?.src;
    if (src) return `<span class="symbol branded"${attr}><img class="brandIcon macIcon" src="${src}" alt="" draggable="false"></span>`;
  }
  const mark = identityIcon(dim, name);
  if (mark) return `<span class="symbol branded"${attr}>${mark}</span>`;
  const fallback = { app: 'grid', node: 'nodes', nic: name?.includes('Wi-Fi') ? 'wifi' : 'network' };
  const icon = dim === 'group' ? groupIcon(name) : I(fallback[dim] || 'globe', 17);
  return `<span class="symbol"${attr}>${icon}</span>`;
}
