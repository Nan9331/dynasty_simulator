import { useState } from 'react';

/**
 * 三档颜色方案（Round 7）
 *
 * 情感类（好感/亲密度）：冰蓝→琥珀→暖红
 *   低 <40: cyan-400（冰蓝 - 冷淡）
 *   中 40-69: amber-400（琥珀 - 一般）
 *   高 ≥70: rose-400（暖红 - 亲密）
 *
 * 状态类（稳定度/健康度等）：暗红→橙黄→翠绿
 *   低 <40: red-500（暗红 - 危险）
 *   中 40-69: amber-400（橙黄 - 一般）
 *   高 ≥70: emerald-400（翠绿 - 优良）
 */
function affectionColor(v) {
  if (v >= 70) return 'text-rose-400';
  if (v >= 40) return 'text-amber-400';
  return 'text-cyan-400';
}
function statusColor(v) {
  if (v >= 70) return 'text-emerald-400';
  if (v >= 40) return 'text-amber-400';
  return 'text-red-500';
}

/** 将英文单引号包裹的文本替换为中文双引号 */
function fixQuotes(text) {
  if (!text || typeof text !== 'string') return text;
  return text.replace(/'([^'\n]{1,60})'/g, '\u201c$1\u201d');
}

/** P4-B fix#6: 去除人物描述末尾的句号（描述片段拼接时句号多余） */
function stripTrailingPunct(text) {
  if (!text || typeof text !== 'string') return text;
  return text.replace(/[。，、；]+$/g, '').trim();
}

/** 确保文本以句号结尾 */
function ensurePeriod(text) {
  if (!text) return text;
  const t = fixQuotes(text.trim());
  if (!t) return t;
  if (['。', '！', '？', '.', '!', '?', '…'].includes(t[t.length - 1])) return t;
  return t + '。';
}

export default function StatusPanel({ gameState }) {
  const [tab, setTab] = useState('protagonist');
  if (!gameState) return null;

  const tabs = [
    { key: 'protagonist', icon: '👤', label: '主角' },
    { key: 'family',      icon: '🏠', label: '家族' },
    { key: 'dynasty',     icon: '🏯', label: '王朝' },
    { key: 'npcs',        icon: '👥', label: '人物' },
  ];

  return (
    <div className="flex flex-col h-full">
      <div className="flex border-b border-[var(--border-subtle)] shrink-0">
        {tabs.map(t => (
          <button key={t.key} onClick={() => setTab(t.key)}
            className={`flex-1 py-2 text-xs font-medium transition-colors
              ${tab === t.key ? 'text-gold-400 border-b-2 border-gold-400 bg-[var(--bg-panel)]/30'
                : 'text-[var(--text-muted)] hover:text-[var(--text-secondary)]'}`}>
            {t.icon} {t.label}
          </button>
        ))}
      </div>
      <div className="flex-1 overflow-y-auto p-3 space-y-3">
        {tab === 'protagonist' && <ProtagonistTab data={gameState.protagonist} />}
        {tab === 'family' && <FamilyTab data={gameState.family} familyTree={gameState.family_tree} />}
        {tab === 'dynasty' && <DynastyTab data={gameState.dynasty} />}
        {tab === 'npcs' && <NpcsTab npcs={gameState.npcs} relationships={gameState.relationships} />}
      </div>
    </div>
  );
}

// ═══════════════════════════════════════
// 主角面板（基本信息 + 财务 + 属性）
// ═══════════════════════════════════════

function ProtagonistTab({ data }) {
  const [showFinanceDetail, setShowFinanceDetail] = useState(false);
  if (!data) return null;

  const attrs = [
    { key: 'health',       icon: '❤️', label: '健康', color: null },
    { key: 'appearance',   icon: '🎭', label: '容貌', color: '#e879a0' },
    { key: 'intelligence', icon: '📚', label: '智慧', color: '#60a5fa' },
    { key: 'leadership',   icon: '👑', label: '统率', color: '#f59e0b' },
    { key: 'martial',      icon: '⚔️', label: '武力', color: '#ef4444' },
    { key: 'worldliness',  icon: '🌐', label: '世故', color: '#8b5cf6' },
    { key: 'reputation',   icon: '📣', label: '名声', color: '#f97316' },
    { key: 'power',        icon: '🔥', label: '权势', color: '#f97316' },
  ];

  const netMonthly = (data.monthly_income || 0) - (data.monthly_expense || 0);
  const hasDetails = (data.income_items?.length > 0 || data.expense_items?.length > 0);

  return (
    <>
      <Card>
        <div className="flex items-baseline gap-2 mb-1">
          <span className="font-serif text-lg text-gold-400 font-semibold">{data.name}</span>
          <span className="text-xs text-[var(--text-muted)]">第{data.generation}代</span>
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-[var(--text-secondary)]">
          <span>📅 {data.age}岁</span>
          <span>🏠 {data.origin}</span>
          <span>📋 {data.career_rank}</span>
          {data.career_path && <span>🛤️ {data.career_path}</span>}
        </div>
        {(data.traits[0] || data.traits[1]) && (
          <div className="flex gap-2 mt-1.5">
            {data.traits.filter(Boolean).map((t, i) => (
              <span key={i} className="text-xs px-2 py-0.5 bg-ink-800 border border-ink-600 rounded text-ink-200">{t}</span>
            ))}
          </div>
        )}
      </Card>

      <Card title="💰 财务">
        <div className="grid grid-cols-3 gap-2 text-center text-xs">
          <div>
            <div className="text-gold-400 font-medium">{data.silver.toFixed(1)}</div>
            <div className="text-[var(--text-muted)]">银两</div>
          </div>
          <div>
            <div className="text-emerald-400 font-medium">+{data.monthly_income.toFixed(1)}</div>
            <div className="text-[var(--text-muted)]">月入</div>
          </div>
          <div>
            <div className="text-vermillion-400 font-medium">-{data.monthly_expense.toFixed(1)}</div>
            <div className="text-[var(--text-muted)]">月支</div>
          </div>
        </div>
        <div className="text-center text-xs mt-1.5 pt-1.5 border-t border-[var(--border-subtle)]">
          <span className="text-[var(--text-muted)]">月度盈亏：</span>
          <span className={netMonthly >= 0 ? 'text-emerald-400 font-medium' : 'text-vermillion-400 font-medium'}>
            {netMonthly >= 0 ? '+' : ''}{netMonthly.toFixed(1)}两
          </span>
        </div>
        {hasDetails && (
          <button onClick={() => setShowFinanceDetail(!showFinanceDetail)}
            className="w-full text-center text-[10px] text-gold-400/60 hover:text-gold-400 mt-1.5 transition-colors">
            {showFinanceDetail ? '▲ 收起明细' : '▼ 展开收支明细'}
          </button>
        )}
        {showFinanceDetail && (
          <div className="mt-2 space-y-2 text-xs">
            {data.income_items?.length > 0 && (
              <div>
                <div className="text-emerald-400/80 font-medium mb-0.5">收入明细</div>
                {data.income_items.map((item, i) => (
                  <div key={i} className="flex justify-between text-[var(--text-secondary)]">
                    <span>{item.label}</span><span className="text-emerald-400">+{item.amount}</span>
                  </div>
                ))}
              </div>
            )}
            {data.expense_items?.length > 0 && (
              <div>
                <div className="text-vermillion-400/80 font-medium mb-0.5">支出明细</div>
                {data.expense_items.map((item, i) => (
                  <div key={i} className="flex justify-between text-[var(--text-secondary)]">
                    <span>{item.label}</span><span className="text-vermillion-400">-{item.amount}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </Card>

      <Card title="📊 属性">
        <div className="space-y-2.5">
          {attrs.map(a => {
            if (a.key === 'health') {
              const v = data.health || 0;
              const hc = v >= 60 ? '#22d3ee' : v >= 30 ? '#fbbf24' : '#dc2626';
              const hd = v >= 80 ? '精力充沛' : v >= 60 ? '身体康健' : v >= 40 ? '体力尚可' : v >= 20 ? '体虚多病' : '命悬一线';
              return (
                <div key={a.key}>
                  <div className="flex items-center justify-between text-xs mb-0.5">
                    <span className="text-[var(--text-secondary)]">{a.icon} {a.label}</span>
                    <span className="text-[var(--text-primary)]">{v} <span className="text-[var(--text-muted)] ml-1">{hd}</span></span>
                  </div>
                  <div className="stat-bar"><div className="stat-bar-fill" style={{ width: `${v}%`, background: hc }} /></div>
                </div>
              );
            }
            const attr = data.attributes?.[a.key];
            if (!attr) return null;
            return (
              <div key={a.key}>
                <div className="flex items-center justify-between text-xs mb-0.5">
                  <span className="text-[var(--text-secondary)]">{a.icon} {a.label}</span>
                  <span className="text-[var(--text-primary)]">{attr.value} <span className="text-[var(--text-muted)] ml-1">{attr.desc}</span></span>
                </div>
                <div className="stat-bar"><div className="stat-bar-fill" style={{ width: `${attr.value}%`, background: a.color }} /></div>
              </div>
            );
          })}
        </div>
      </Card>
    </>
  );
}

// ═══════════════════════════════════════
// 家族面板（概况→产业→后宅→子嗣→仆从→族谱）
// ═══════════════════════════════════════

function FamilyTab({ data, familyTree }) {
  if (!data) return null;

  const familyName = data.family_name || '—';
  const generation = data.generation || 1;
  const spouses = data.spouses || [];
  const children = data.children || [];
  const servants = data.servants || [];
  const properties = data.properties || [];
  const stability = data.household?.stability;
  const treeMembers = buildFamilyTreeDisplay(familyTree || [], spouses, children);

  return (
    <>
      <Card title="📊 家族概况">
        <div className="grid grid-cols-2 gap-2 text-xs">
          {[
            ['家名', familyName],
            ['世代', `第${generation}代`],
            ['声望', fixQuotes(data.household?.family_summary) || '—'],
            ['字辈', ensurePeriod(data.household?.generation_chars) || '—'],
          ].map(([label, val]) => (
            <div key={label} className="bg-[var(--bg-panel)] rounded p-1.5">
              <div className="text-[var(--text-muted)]">{label}</div>
              <div className="text-[var(--text-secondary)] mt-0.5">{val || '—'}</div>
            </div>
          ))}
        </div>
        <div className="mt-2 pt-2 border-t border-[var(--border-subtle)] flex flex-wrap gap-x-4 text-xs text-[var(--text-muted)]">
          {stability !== undefined && (
            <span>后宅稳定度：<span className={statusColor(stability)}>{stability}</span></span>
          )}
          <span>继承人：{data.household?.heir_status || '暂无'}</span>
        </div>
      </Card>

      {properties.length > 0 && (
        <Card title="🏪 产业">
          <div className="space-y-1">
            {properties.map(p => (
              <div key={p.id} className="flex items-center justify-between text-xs">
                <span className="text-[var(--text-primary)]">{p.name} <span className="text-[var(--text-muted)]">({p.type})</span></span>
                <span className="text-emerald-400">+{p.monthly_income}两/月</span>
              </div>
            ))}
          </div>
        </Card>
      )}

      {spouses.length > 0 && (
        <Card title="💒 后宅">
          <div className="space-y-3">
            {spouses.map(s => {
              const blkColor = s.blackening >= 50 ? 'text-red-500' : s.blackening >= 30 ? 'text-amber-400' : 'text-emerald-400';
              return (
                <div key={s.id} className="border border-[var(--border-subtle)] rounded p-2 text-xs">
                  {/* 第一行：姓名 + 等级 + 年龄 */}
                  <div className="flex items-center justify-between">
                    <div>
                      <span className="text-pink-400 font-medium">{s.name}</span>
                      <span className="text-[var(--text-muted)] ml-1">({s.rank})</span>
                      <span className="text-[var(--text-muted)] ml-1">{s.age}岁</span>
                    </div>
                  </div>
                  {/* 第二行：好感 · 健康 · 黑化 + 恩宠标签 */}
                  <div className="flex flex-wrap items-center gap-x-1 mt-1 text-[var(--text-muted)]">
                    <span>好感<span className={affectionColor(s.affection)}>{s.affection}</span></span>
                    <span className="text-[var(--border-subtle)]">·</span>
                    <span>健康<span className={statusColor(s.health)}>{s.health}</span></span>
                    <span className="text-[var(--border-subtle)]">·</span>
                    <span>黑化<span className={blkColor}>{s.blackening}</span></span>
                    <span className={`ml-1.5 px-1.5 py-0.5 rounded text-[10px] border ${
                      s.favor_status === '受宠' ? 'text-rose-400 border-rose-600/30 bg-rose-900/20'
                      : s.favor_status === '冷落' ? 'text-cyan-400 border-cyan-600/30 bg-cyan-900/20'
                      : 'text-amber-400 border-amber-600/30 bg-amber-900/20'
                    }`}>{s.favor_status || '平常'}</span>
                  </div>
                  {/* 第三行：性格 · 能力 */}
                  <div className="text-[var(--text-muted)] mt-1">
                    {(() => {
                      const parts = [
                        stripTrailingPunct(s.personality),
                        s.ability_desc ? `能力：${stripTrailingPunct(s.ability_desc)}` : (typeof s.ability === 'number' ? `能力${s.ability}` : null),
                      ].filter(Boolean);
                      return parts.map((p, i) => (
                        <span key={i}>
                          {i > 0 && <span className="text-[var(--border-subtle)]"> · </span>}
                          {p}
                        </span>
                      ));
                    })()}
                  </div>
                  {/* 怀孕状态 */}
                  {!!s.is_pregnant && (
                    <div className="text-pink-400/80 mt-0.5">🤰 怀孕{s.pregnancy_months}月</div>
                  )}
                  {/* 出身/母家 */}
                  {s.origin && (
                    <div className="text-[10px] text-[var(--text-muted)] bg-[var(--bg-panel)] rounded px-1.5 py-0.5 mt-1">
                      出身：{s.origin}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
          {stability !== undefined && (
            <div className="text-[10px] text-[var(--text-muted)] mt-1.5 pt-1 border-t border-[var(--border-subtle)]">
              后宅稳定度：<span className={statusColor(stability)}>{stability}</span>
            </div>
          )}
        </Card>
      )}

      {children.length > 0 && (
        <Card title="🌸 子嗣">
          <div className="space-y-2">
            {children.map(c => (
              <div key={c.id} className="border border-[var(--border-subtle)] rounded p-2 text-xs">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className={`w-1.5 h-1.5 rounded-full ${c.sex === '女' ? 'bg-pink-400' : 'bg-blue-400'}`} />
                    <span className="text-[var(--text-primary)] font-medium">{c.name}</span>
                    <span className="text-[var(--text-muted)]">{c.sex} · {c.age}岁</span>
                  </div>
                  {c.is_heir && <span className="text-gold-400 text-[10px] border border-gold-600/40 rounded px-1">继承人</span>}
                </div>
                <div className="text-[var(--text-muted)] mt-0.5">
                  {(() => {
                    const parts = [
                      c.is_legitimate ? '嫡出' : '庶出',
                      c.father_name ? `生父：${c.father_name}` : null,
                      c.growth_stage,
                      c.current_status,
                    ].filter(Boolean);
                    return parts.map((p, i) => (
                      <span key={i}>
                        {i > 0 && <span className="text-[var(--border-subtle)]"> · </span>}
                        {p}
                      </span>
                    ));
                  })()}
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {servants.length > 0 && (
        <Card title="🧑‍🤝‍🧑 仆从">
          <div className="space-y-2">
            {servants.map(s => (
              <div key={s.id} className="border border-[var(--border-subtle)] rounded p-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="text-[var(--text-primary)]">
                    {s.name} <span className="text-[var(--text-muted)]">({s.role})</span>
                    {s.master_name && <span className="text-[var(--text-muted)]"> · <span className="text-sky-400/70">{s.master_name}</span></span>}
                  </span>
                  <span className="text-[var(--text-muted)]">{s.age}岁</span>
                </div>
                <div className="text-[var(--text-muted)] mt-0.5">
                  {stripTrailingPunct(s.personality) && <><span>{stripTrailingPunct(s.personality)}</span><span className="text-[var(--border-subtle)]"> · </span></>}
                  <span>忠诚<span className={statusColor(s.loyalty)}>{s.loyalty}</span></span>
                  {s.discretion != null && <><span className="text-[var(--border-subtle)]"> · </span><span>慎密<span className={statusColor(s.discretion)}>{s.discretion}</span></span></>}
                  <span className="text-[var(--border-subtle)]"> · </span>
                  <span>月{s.monthly_cost}两</span>
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {data.generation_history?.length > 0 && (
        <Card title="📜 世代历史">
          <div className="space-y-2">
            {data.generation_history.map((gen, i) => (
              <div key={i} className="text-xs border-l-2 border-gold-600/30 pl-2">
                <div className="text-gold-400/80 font-medium">第{gen.generation}代 {gen.name}</div>
                <div className="text-[var(--text-muted)]">{gen.summary || gen.career_rank || '—'}</div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {treeMembers.length > 0 && (
        <Card title="🌳 族谱">
          <div className="space-y-1">
            {treeMembers.map((m, i) => (
              <div key={i} className="flex items-center gap-2 text-xs">
                <span className={`w-1.5 h-1.5 rounded-full ${
                  m.is_protagonist ? 'bg-gold-400' : m.sex === '女' ? 'bg-pink-400' : 'bg-blue-400'
                }`} />
                <span className={m.is_protagonist ? 'text-gold-400 font-medium' : 'text-[var(--text-primary)]'}>{m.name}</span>
                <span className="text-[var(--text-muted)]">
                  {m.sex} · {m.displayRelation} · {m.status}
                  {m.career_peak ? ` · ${m.career_peak}` : ''}
                </span>
              </div>
            ))}
          </div>
        </Card>
      )}
    </>
  );
}

/**
 * #1: 族谱关系推断
 * 女儿→"子"(长子/次子/三子), 男儿→"男"(长男/次男/三男)
 * 父→父亲, 母→母亲
 */
function buildFamilyTreeDisplay(tree, spouses, children) {
  if (!tree || tree.length === 0) return [];
  const protagonist = tree.find(m => m.is_protagonist);
  if (!protagonist) return [];

  const childBirthOrders = {};
  if (children.length > 0) {
    const sorted = [...children].sort((a, b) => (b.age || 0) - (a.age || 0));
    const ordinals = ['长', '次', '三', '四', '五', '六', '七', '八', '九', '十'];
    let fIdx = 0, mIdx = 0;
    sorted.forEach(c => {
      if (c.sex === '女') {
        childBirthOrders[c.name] = `${ordinals[fIdx] || (fIdx + 1)}子`;
        fIdx++;
      } else {
        childBirthOrders[c.name] = `${ordinals[mIdx] || (mIdx + 1)}男`;
        mIdx++;
      }
    });
  }

  const spouseRankMap = {};
  spouses.forEach(s => { spouseRankMap[s.name] = s.rank; });

  return tree.map(member => {
    let displayRelation = '族人';
    if (member.is_protagonist) {
      displayRelation = '当家';
    } else if (spouseRankMap[member.name]) {
      displayRelation = spouseRankMap[member.name];
    } else if (childBirthOrders[member.name]) {
      displayRelation = childBirthOrders[member.name];
    } else {
      const pf = protagonist.father_tree_id;
      const pm = protagonist.mother_tree_id;
      if (member.id === pf) displayRelation = '父亲';
      else if (member.id === pm) displayRelation = '母亲';
      else if (member.father_tree_id === null && member.mother_tree_id === null) {
        displayRelation = member.sex === '女' ? '母辈' : '父辈';
      }
    }
    return { ...member, displayRelation, status: member.death_year ? '已故' : '在世' };
  });
}

// ═══════════════════════════════════════
// 王朝面板（保留近况作为参考）
// ═══════════════════════════════════════

function DynastyTab({ data }) {
  if (!data) return null;
  // P2-fix: 过滤掉无实质内容的太后条目（如 "太后：无"）
  const dowagers = (data.dowagers || []).filter(d =>
    d.is_deceased || d.name || d.age || d.ability != null || d.personality
  );

  return (
    <>
      <Card title="📊 朝局总览">
        <div className="grid grid-cols-2 gap-2 text-xs">
          {[
            ['朝堂', data.court_status],
            ['经济', data.economy_status],
            ['军情', data.military_status],
            ['文化', data.culture_status],
          ].map(([label, val]) => (
            <div key={label} className="bg-[var(--bg-panel)] rounded p-1.5">
              <div className="text-[var(--text-muted)]">{label}</div>
              <div className="text-[var(--text-secondary)] text-xs mt-0.5 leading-snug">{ensurePeriod(val) || '—'}</div>
            </div>
          ))}
        </div>
      </Card>

      <Card title="👑 皇帝">
        <div className="text-xs space-y-1">
          <div className="flex items-baseline gap-2">
            <span className="text-gold-400 font-medium">{data.emperor.name}</span>
            <span className="text-[var(--text-muted)]">{data.emperor.age}岁 · 健康{data.emperor.health}</span>
          </div>
          <div className="text-[var(--text-secondary)]">{stripTrailingPunct(data.emperor.ability)} · {stripTrailingPunct(data.emperor.personality)}</div>
          {data.emperor.status && (
            <p className="text-[var(--text-muted)] leading-relaxed mt-1 pt-1 border-t border-[var(--border-subtle)]">
              {ensurePeriod(data.emperor.status)}
            </p>
          )}
        </div>
      </Card>

      {data.empress?.name && (
        <Card title="👸 皇后">
          <div className="text-xs space-y-1">
            <div className="flex items-baseline gap-2">
              <span className="text-pink-400 font-medium">{data.empress.name}</span>
              <span className="text-[var(--text-muted)]">{data.empress.age}岁 · 健康{data.empress.health}</span>
            </div>
            <div className="text-[var(--text-secondary)]">
              {[stripTrailingPunct(data.empress.personality),
                typeof data.empress.ability === 'number' ? `能力${data.empress.ability}` : stripTrailingPunct(data.empress.ability),
              ].filter(Boolean).join(' · ')}
            </div>
            {data.empress.family && (
              <div className="text-[10px] text-[var(--text-muted)] bg-[var(--bg-panel)] rounded px-1.5 py-0.5 mt-1">
                出身：{fixQuotes(data.empress.family)}
              </div>
            )}
            {data.empress.status && (
              <p className="text-[var(--text-muted)] leading-relaxed mt-1 pt-1 border-t border-[var(--border-subtle)]">
                {ensurePeriod(data.empress.status)}
              </p>
            )}
          </div>
        </Card>
      )}

      {/* #4: 太后/太皇太后用与皇后同样的结构化卡片格式 */}
      {dowagers.length > 0 ? (
        dowagers.map((d, i) => (
          <Card key={i} title={`🪷 ${d.title}`}>
            <div className={`text-xs space-y-1 ${d.is_deceased ? 'opacity-50' : ''}`}>
              {d.is_deceased && !d.name ? (
                <p className="text-[var(--text-muted)]">已逝</p>
              ) : (
                <>
                  {d.name && (
                    <div className="flex items-baseline gap-2">
                      <span className="text-purple-400 font-medium">{d.name}</span>
                      {d.age && <span className="text-[var(--text-muted)]">{d.age}岁{d.health != null ? ` · 健康${d.health}` : ''}</span>}
                      {d.is_deceased && <span className="text-[var(--text-muted)] text-[10px] bg-[var(--bg-panel)] rounded px-1">已逝</span>}
                    </div>
                  )}
                  {(d.personality || d.ability != null) && (
                    <div className="text-[var(--text-secondary)]">
                      {[stripTrailingPunct(d.personality),
                        typeof d.ability === 'number' ? `能力${d.ability}` : stripTrailingPunct(d.ability),
                      ].filter(Boolean).join(' · ')}
                    </div>
                  )}
                  {d.family && (
                    <div className="text-[10px] text-[var(--text-muted)] bg-[var(--bg-panel)] rounded px-1.5 py-0.5 mt-1">
                      母家：{fixQuotes(d.family)}
                    </div>
                  )}
                  {/* 如果没有结构化字段，回退到原始 info 文本 */}
                  {!d.name && d.info && (
                    <p className="text-[var(--text-secondary)] leading-relaxed">{fixQuotes(d.info)}</p>
                  )}
                  {d.status && (
                    <p className="text-[var(--text-muted)] leading-relaxed mt-1 pt-1 border-t border-[var(--border-subtle)]">
                      {ensurePeriod(d.status)}
                    </p>
                  )}
                </>
              )}
            </div>
          </Card>
        ))
      ) : (
        data.dowager_info && data.dowager_info !== '无' && (
          <Card title="🪷 太后">
            <div className="text-xs space-y-1">
              <p className="text-[var(--text-secondary)] leading-relaxed">{fixQuotes(data.dowager_info)}</p>
            </div>
          </Card>
        )
      )}

      {data.heirs_info && (
        <Card title="🏛️ 皇嗣">
          <div className="text-xs space-y-1">
            <p className="text-[var(--text-secondary)] leading-relaxed">{fixQuotes(data.heirs_info)}</p>
            {data.heirs_status && (
              <p className="text-[var(--text-muted)] leading-relaxed mt-1 pt-1 border-t border-[var(--border-subtle)]">
                {ensurePeriod(data.heirs_status)}
              </p>
            )}
          </div>
        </Card>
      )}
    </>
  );
}

// ═══════════════════════════════════════
// NPC / 人物面板
// ═══════════════════════════════════════

function NpcsTab({ npcs, relationships }) {
  if (!npcs?.length) {
    return <p className="text-sm text-[var(--text-muted)] text-center py-8">尚未结识任何人物</p>;
  }

  // 关系网：优先用 relationships 数据，否则从 NPC 数据派生
  const relData = (relationships?.length > 0)
    ? relationships
    : npcs.filter(n => n.relation_to_protagonist).map(n => ({
        person_b: n.name,
        relation_type: n.relation_to_protagonist,
        affinity: n.affinity,
      }));

  return (
    <>
      {relData.length > 0 && (
        <Card title="🔗 关系网">
          <div className="space-y-1">
            {relData.map((r, i) => (
              <div key={i} className="flex items-center justify-between text-xs">
                <span className="text-[var(--text-primary)]">
                  {r.person_b} <span className="text-[var(--text-muted)]">({r.relation_type})</span>
                </span>
                <span className={affectionColor(r.affinity)}>♥ {r.affinity}</span>
              </div>
            ))}
          </div>
        </Card>
      )}

      <Card title={`👥 已识NPC (${npcs.length})`}>
        <div className="space-y-2">
          {npcs.map(n => (
            <div key={n.id} className="border border-[var(--border-subtle)] rounded p-2 text-xs">
              <div className="flex items-baseline justify-between">
                <span className="text-[var(--text-primary)] font-medium">{n.name}</span>
                <span className={affectionColor(n.affinity)}>♥ {n.affinity}</span>
              </div>
              <div className="text-[var(--text-muted)] mt-0.5">
                {n.sex} · {n.age}岁 · {n.role || n.position}
              </div>
              {n.relation_to_protagonist && (
                <div className="text-[var(--text-muted)]">关系：{n.relation_to_protagonist}</div>
              )}
            </div>
          ))}
        </div>
      </Card>
    </>
  );
}

// ═══════════════════════════════════════
function Card({ title, children }) {
  return (
    <div className="bg-[var(--bg-card)]/60 border border-[var(--border-subtle)] rounded-lg p-3">
      {title && <h3 className="text-xs font-medium text-gold-400/80 mb-2 tracking-wide">{title}</h3>}
      {children}
    </div>
  );
}
