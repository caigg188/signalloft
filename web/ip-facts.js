// One normalized value per provider per field. Registration and routing never cast GeoIP votes.
import { codes, nameOf } from './regions.js';
const english = new Intl.DisplayNames(['en'], { type: 'region' });
const fold = (v) =>
  v
    .normalize('NFKD')
    .replace(/\p{M}/gu, '')
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]/gu, '');
const aliases = new Map([
  ['usa', 'US'],
  ['unitedstatesofamerica', 'US'],
  ['uk', 'GB'],
  ['hongkong', 'HK'],
  ['macao', 'MO'],
  ['macau', 'MO'],
  ['republicofkorea', 'KR'],
  ['korearepublicof', 'KR'],
  ['taiwanprovinceofchina', 'TW'],
  ['russianfederation', 'RU'],
  ['vietnam', 'VN'],
  ['turkey', 'TR'],
]);
for (const code of codes) {
  for (const name of [code, english.of(code), nameOf(code)]) aliases.set(fold(name), code);
}
const codeOf = (geo) => aliases.get(fold(geo?.code || geo?.country || '')) || '';
export const country = (geo) => nameOf(codeOf(geo)) || geo?.country || '';
export const asn = (v) => (v ? 'AS' + v : '');

function tally(values) {
  const counts = new Map();
  let total = 0;
  for (const value of values) {
    if (!value) continue;
    counts.set(value, (counts.get(value) || 0) + 1);
    total++;
  }
  const hits = Math.max(0, ...counts.values());
  const winner = hits >= 2 && 2 * hits > total ? [...counts.keys()].find((k) => counts.get(k) === hits) : '';
  const note = !total ? '暂无数据' : total === 1 ? '仅单源' : (winner ? '' : '最高 ') + `${hits}/${total}`;
  return { winner, hits, total, mixed: counts.size > 1, note };
}

function geography(data, rir) {
  const geos = data.map((p) => p.geo).filter(Boolean);
  const countries = tally(geos.map(codeOf));
  const code = countries.winner;
  // Never combine a winning country with another country's city or substitute a region for a city.
  const cities = geos.filter((g) => code && codeOf(g) === code && g.city).map((g) => g.city);
  const cityVotes = tally(cities.map(fold));
  const city = cityVotes.winner && cities.find((v) => fold(v) === cityVotes.winner);
  const used = nameOf(code);
  const single = countries.total === 1 ? nameOf(geos.map(codeOf).find(Boolean)) : '';
  const location = used
    ? [used, city || (cityVotes.total > 1 ? '城市有分歧' : '城市待确认')].join(' · ')
    : single
      ? `${single} · 单源参考`
      : countries.total
        ? '国家或地区有分歧'
        : '使用地未知';
  const registered = rir?.state === 'ok' ? nameOf(rir.registered_code) : '';
  const alignment = !registered || !code ? '待确认' : rir.registered_code === code ? '一致' : '不一致';
  return { code, countries, cityVotes, city, location, registered, used, alignment };
}

const usages = {
  residential: '住宅宽带',
  datacenter: '机房托管',
  hosting: '机房托管',
  wireless: '无线网络',
  business: '企业网络',
  commercial: '商业带宽',
  mobile: '移动网络',
  education: '教育网络',
  government: '政府网络',
};
export function usage(p) {
  // An ISP or ASN category alone does not tell us what kind of line this address uses.
  // Layer3's address type is separate from both network.type and paid proxy detection.
  const kind = (p.usage || p.classification)?.toLowerCase();
  if (Object.hasOwn(usages, kind)) return usages[kind];
  if (p.signals?.hosting) return '机房托管';
  if (p.signals?.mobile) return '移动网络';
  return '';
}
function compare(rows, key) {
  const votes = rows.map((p) => p.signals?.[key]).filter((v) => typeof v === 'boolean');
  const hits = votes.filter(Boolean).length,
    total = votes.length;
  const mixed = hits > 0 && hits < total;
  const label = !total ? '未知' : mixed ? '多库分歧' : hits ? '命中' : '未命中';
  const note = !total ? '没有同口径结果' : `${hits} / ${total} 家命中`;
  return { label, note, hits, mixed, total };
}

function useEvidence(data, hosting) {
  const votes = data.map(usage).filter(Boolean);
  const types = [...new Set(votes)];
  const mixed = types.length > 1 || hosting.mixed;
  const typeVotes = tally(votes);
  let label = types[0] || '';
  if (mixed) {
    label = types.includes('住宅宽带') ? '住宅有分歧' : '用途有分歧';
    if (types.length > 1 && typeVotes.winner) label = '倾向' + typeVotes.winner;
  }
  const counted = types.map((type) => `${type} ${votes.filter((v) => v === type).length}`);
  const note =
    types.length > 1
      ? counted.join(' · ')
      : hosting.mixed
        ? '机房标记有分歧'
        : votes.length > 1
          ? `${votes.length} 家分类一致`
          : votes.length
            ? '单源 · ' + data.find(usage).name
            : '暂无明确接入类型';
  return { usage: label, typeNote: note, typeMixed: mixed, typeVotes };
}

export const signals = {
  proxy: '代理',
  public_proxy: '公共代理',
  vpn: 'VPN',
  tor: 'Tor',
  relay: '隐私中继',
  anonymous: '匿名网络',
  hosting: '机房',
  compromised: '受控设备',
  scraper: '采集器',
  abuser: '滥用',
  blocklist: '黑名单',
  fraud: '欺诈',
  scam: '诈骗',
  mobile: '移动网络',
  anycast: 'Anycast',
};
function riskEvidence(data) {
  const keys = Object.keys(signals).filter((k) => !['mobile', 'anycast'].includes(k));
  const hits = keys.filter((k) => data.some((p) => p.signals?.[k] === true));
  const known = data.some((p) => keys.some((k) => typeof p.signals?.[k] === 'boolean'));
  const scores = data.filter((p) => p.score != null).map((p) => `${p.name} ${p.score}`);
  return {
    lead: hits.length ? signals[hits[0]] + (hits.length > 1 ? '等 ' + hits.length + ' 项' : '标记') : '',
    known,
    summary: hits.length
      ? hits.map((k) => signals[k]).join('、')
      : known
        ? '已返回的标记均未命中'
        : '暂无可比标记',
    scores,
  };
}

export function facts(report) {
  const rows = [...new Map(report.providers.map((p) => [p.id, p])).values()];
  const by = Object.fromEntries(rows.map((p) => [p.id, p]));
  const data = rows.filter((p) => !['ripe', 'rir', 'radar'].includes(p.id) && p.state !== 'unsupported');
  const available = rows.filter((p) => !['unsupported', 'unconfigured'].includes(p.state));
  const valid = data.filter((p) => p.state === 'ok');
  const agreed = report.asns.length === 1 ? report.asns[0] : null;
  const anchor = valid.find((p) => p.asn === agreed && p.org);
  const org = agreed ? anchor?.org : !report.asns.length ? valid.find((p) => p.org)?.org : '';
  const hosting = compare(valid, 'hosting');
  const ratings = valid.map((p) => p.score).filter(Number.isFinite);
  return {
    rows,
    data,
    org,
    ...geography(valid, by.rir),
    ...useEvidence(valid, hosting),
    risk: riskEvidence(valid),
    riskConflict: ratings.length > 1 && Math.max(...ratings) - Math.min(...ratings) >= 60,
    abuser: compare(valid, 'abuser'),
    proxy: compare(valid, 'proxy'),
    vpn: compare(valid, 'vpn'),
    tor: compare(valid, 'tor'),
    pub: compare(valid, 'public_proxy'),
    radar: by.radar,
    ripe: by.ripe,
    rir: by.rir,
    network: report.asns.map(asn).join(' / '),
    coverage: `${available.filter((p) => p.state === 'ok').length} / ${available.length}`,
  };
}
