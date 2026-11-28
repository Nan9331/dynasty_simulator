import { useEffect, useRef, useState } from 'react';

const STAT_LABELS = {
  appearance: '容貌', intelligence: '智慧', leadership: '统率',
  martial: '武力', worldliness: '世故', reputation: '名声',
  power: '权势', health: '健康',
};
const STAT_CN_TO_KEY = {
  '容貌': 'appearance', '外貌': 'appearance', '智慧': 'intelligence',
  '统率': 'leadership', '武力': 'martial', '世故': 'worldliness',
  '名声': 'reputation', '权势': 'power', '健康': 'health',
};

function fixQuotes(text) {
  if (!text || typeof text !== 'string') return text;
  return text.replace(/'([^'\n]{1,60})'/g, '\u201c$1\u201d');
}

/** 确保文本以句号结尾 */
function ensurePeriod(text) {
  if (!text) return text;
  const t = fixQuotes(text.trim());
  if (!t) return t;
  if (['。', '！', '？', '.', '!', '?', '…'].includes(t[t.length - 1])) return t;
  return t + '。';
}

/**
 * 叙事面板 — Round 12
 *
 * R12 修复:
 *   - 历史回合内容快照（朝局总览/皇室近况/家族评价不再丢失）
 *   - 下季预估标题字号匹配季度结算
 *   - 局势推演改紫色系，皇室近况改玫瑰色
 *   - 伪打字机效果（最新回合逐段淡入）
 */
export default function NarrativePanel({ narrativeHistory, turnResult, loading, dynastyData, familyData, streamingEvents }) {
  const scrollRef = useRef(null);

  const hasStreamingContent = loading && streamingEvents &&
    (streamingEvents.turnPreview ||
     (streamingEvents.national_events?.length > 0) ||
     (streamingEvents.family_events?.length > 0));

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [narrativeHistory, loading, streamingEvents]);

  // 空历史 + 无流式内容 → 显示占位
  if ((!narrativeHistory || narrativeHistory.length === 0) && !hasStreamingContent) {
    if (loading) {
      // 加载中但流式事件尚未到达 → 显示等待动画
      return (
        <div className="flex items-center justify-center h-full text-gold-400/70 font-serif">
          <div className="loading-ripple" style={{ width: 8, height: 8, marginRight: 8 }} />
          <span className="text-sm">正在生成游戏世界…</span>
        </div>
      );
    }
    return (
      <div className="flex items-center justify-center h-full text-[var(--text-muted)] font-serif text-lg">
        <span>等待故事开始…</span>
      </div>
    );
  }

  return (
    <div ref={scrollRef} className="h-full overflow-y-auto px-4 md:px-6 py-4 space-y-6">
      {narrativeHistory && narrativeHistory.map((entry, idx) => (
        <NarrativeEntry key={idx} entry={entry} isLatest={idx === narrativeHistory.length - 1 && !hasStreamingContent}
          dynastyData={entry.dynastySnapshot || (idx === narrativeHistory.length - 1 ? dynastyData : null)}
          familyData={entry.familySnapshot || (idx === narrativeHistory.length - 1 ? familyData : null)} />
      ))}
      {hasStreamingContent && (
        <StreamingPreview streamingEvents={streamingEvents} />
      )}
      {loading && (
        <div className="flex items-center gap-2 py-4 text-gold-400/70 font-serif">
          <div className="loading-ripple" style={{ width: 8, height: 8 }} />
          <span className="text-sm">
            {hasStreamingContent ? '继续生成中…' : '笔墨正在挥毫…'}
          </span>
        </div>
      )}
    </div>
  );
}

/**
 * 流式预览 — API 生成过程中实时展示
 * 
 * 渲染顺序：
 * 1. turnPreview: 仅显示玩家选择（属性/季度等数据依赖AI结果，不在此展示）
 * 2. 流式叙事事件（天下大事、家族动态）— API 生成过程中逐条到达
 * 
 * 注意：属性变化、产业变动、季度结算、下季预估等均由 AI 驱动，
 * 在完整结果到达前数据不完整，因此不在预览中显示（由 complete 事件的
 * NarrativeEntry 统一渲染最终版本）。
 */
function StreamingPreview({ streamingEvents }) {
  const { national_events = [], family_events = [], turnPreview } = streamingEvents || {};
  const choiceTitle = turnPreview?.choice_title;

  // 一次性支出（婚礼等）是确定的，可以提前显示
  const oneTimeExpenses = turnPreview?.one_time_expenses || [];

  return (
    <div className="space-y-4 panel-enter">
      {/* ── 玩家选择（确定不变）── */}
      {choiceTitle && (
        <div className="text-sm font-serif text-gold-300/90">
          <span className="text-gold-500/60">▸ </span>{fixQuotes(choiceTitle)}
        </div>
      )}
      {oneTimeExpenses.length > 0 && (
        <div className="text-xs text-yellow-400/80 font-serif">
          {oneTimeExpenses.map((e, i) => (
            <span key={i}>{i > 0 && '、'}{e.label}{Math.round(e.amount)}两</span>
          ))}
        </div>
      )}

      {/* ── 分割线（有选择且叙事将到来时） ── */}
      {choiceTitle && (national_events.length > 0 || family_events.length > 0) && (
        <div className="flex items-center gap-3">
          <div className="h-px flex-1 bg-gradient-to-r from-transparent via-[var(--border-subtle)] to-transparent" />
        </div>
      )}

      {/* ── 流式叙事事件 ── */}
      {national_events.length > 0 && (
        <div>
          <SectionHeader icon="🌍" title="天下大事" color="orange" />
          <div className="space-y-3 ml-1">
            {national_events.map((evt, i) => (
              <div key={i} className="panel-enter" style={{ animationDelay: `${i * 80}ms` }}>
                <p className="text-sm font-serif font-medium text-[var(--text-primary)]">{evt.title}</p>
                <p className="text-sm font-serif text-[var(--text-secondary)] leading-relaxed mt-0.5">{fixQuotes(evt.description)}</p>
              </div>
            ))}
          </div>
        </div>
      )}
      {family_events.length > 0 && (
        <div>
          <SectionHeader icon="🏘️" title="家族动态" color="emerald" />
          <div className="space-y-3 ml-1">
            {family_events.map((evt, i) => (
              <div key={i} className="panel-enter" style={{ animationDelay: `${i * 80}ms` }}>
                <p className="text-sm font-serif font-medium text-[var(--text-primary)]">{evt.title}</p>
                <p className="text-sm font-serif text-[var(--text-secondary)] leading-relaxed mt-0.5">{fixQuotes(evt.description)}</p>
                {evt.consequences && <p className="text-xs text-[var(--text-muted)] mt-0.5">→ {fixQuotes(evt.consequences)}</p>}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function TurnDivider({ meta }) {
  if (!meta) return null;
  return (
    <div className="flex items-center gap-3">
      <div className="h-px flex-1 bg-gradient-to-r from-transparent via-[var(--border-subtle)] to-transparent" />
      <span className="text-xs text-[var(--text-muted)] font-serif shrink-0">
        {meta.title} · 第{meta.current_turn}回合
      </span>
      <div className="h-px flex-1 bg-gradient-to-r from-[var(--border-subtle)] via-transparent to-transparent" />
    </div>
  );
}

function NarrativeEntry({ entry, isLatest, dynastyData, familyData }) {
  // P4-B fix#1: 标记动画已播放，切换面板回来后不重播
  const [animated, setAnimated] = useState(false);
  useEffect(() => {
    if (isLatest && !animated) {
      const timer = setTimeout(() => setAnimated(true), 1600);
      return () => clearTimeout(timer);
    }
  }, [isLatest]);

  if (entry.type === 'resume') {
    return (
      <div className="panel-enter">
        <div className="text-center py-4">
          <span className="text-[var(--text-muted)] font-serif text-sm">── 继续 {entry.meta?.title || '游戏'} ──</span>
        </div>
      </div>
    );
  }

  if (entry.type === 'recovered') {
    return (
      <div className="panel-enter">
        <TurnDivider meta={entry.meta} />
        {entry.input && <PlayerChoiceDisplay input={entry.input} optionTitles={entry.optionTitles} optionsFull={entry.optionsFull} optionsContext={entry.optionsContext} />}
        <div className="mx-4 my-3 px-3 py-2 bg-gold-700/10 border border-gold-600/20 rounded text-sm text-gold-300/80">
          ⚠ 网络波动，回合已在服务器执行但叙事未能送达。游戏状态已同步，可继续操作。
        </div>
      </div>
    );
  }

  const narrative = entry.type === 'init' ? entry.data
    : entry.type === 'turn' ? entry.data?.narrative
    : entry.type === 'succession' ? entry.data?.narrative : null;
  if (!narrative) return null;

  const turnData = entry.type === 'turn' ? entry.data : null;
  const { allStatChanges, propertyMessages, filteredMessages } = turnData
    ? parseAllResults(turnData) : { allStatChanges: {}, propertyMessages: [], filteredMessages: [] };
  const hasStatChanges = Object.keys(allStatChanges).length > 0 && Object.values(allStatChanges).some(v => v.delta !== 0);

  const qb = turnData?.quarterly_breakdown;
  const qf = turnData?.quarterly_forecast;
  const allReasoning = [...(turnData?.plotline_messages || []), ...(turnData?.reasoning_results || [])].filter(Boolean);
  const dynastyEvents = turnData?.dynasty_events || [];
  const isInit = entry.type === 'init';

  return (
    <div className={`space-y-4 ${isLatest && !animated ? 'panel-enter stagger-reveal' : ''}`}>

      {/* INIT: 分割线在最顶部 */}
      {isInit && <TurnDivider meta={entry.meta} />}

      {/* TURN: 选择 + 结算 */}
      {entry.input && <PlayerChoiceDisplay input={entry.input} optionTitles={entry.optionTitles} optionsFull={entry.optionsFull} optionsContext={entry.optionsContext} />}
      {hasStatChanges && <StatChangesDisplay statChanges={allStatChanges} />}
      {propertyMessages.length > 0 && (
        <div className="space-y-0.5">{propertyMessages.map((m, i) => <p key={i} className="text-xs text-gold-400/80 font-serif">{fixQuotes(m)}</p>)}</div>
      )}
      {turnData?.birth_event && <p className="text-xs text-pink-400 font-serif">🎒 {typeof turnData.birth_event === 'string' ? fixQuotes(turnData.birth_event) : `${turnData.birth_event.name}降生！`}</p>}
      {turnData?.career_change && <div className="text-xs text-gold-400 font-serif">🏛️ {typeof turnData.career_change === 'string' ? fixQuotes(turnData.career_change) : `仕途变动：${turnData.career_change.old_rank || '—'} → ${turnData.career_change.new_rank || '—'}`}</div>}
      {filteredMessages.length > 0 && (
        <div className="space-y-0.5">{filteredMessages.map((m, i) => <p key={i} className="text-xs text-[var(--text-muted)] font-serif">{fixQuotes(m)}</p>)}</div>
      )}
      {qb?.totals && <QuarterlyBreakdown data={qb} oneTimeExpenses={turnData?.one_time_expenses} />}
      {qf && Object.keys(qf).length > 0 && <QuarterlyForecast data={qf} currentQuarterly={qb} />}
      {turnData?.succession_trigger === 'death' && (
        <div className="bg-vermillion-900/30 border border-vermillion-700/40 rounded-lg p-3">
          <p className="text-vermillion-300 font-serif text-sm">⚰️ 主角已故，家族必须选择新的掌权者…</p>
        </div>
      )}

      {/* TURN: 分割线 */}
      {!isInit && <TurnDivider meta={entry.meta} />}

      {/* ═══ 事件叙事区（先事件，再总结） ═══ */}

      {/* 王朝大事 — 系统触发的突发事件速报，放在天下大事（AI叙事展开）之前 */}
      {dynastyEvents.length > 0 && (
        <div>
          <SectionHeader icon="🏛️" title="王朝大事" color="rose" />
          <div className="space-y-3 ml-1">
            {dynastyEvents.map((evt, i) => {
              if (typeof evt === 'string') {
                return <p key={i} className="text-sm font-serif text-gold-300">{fixQuotes(evt)}</p>;
              }
              const typeIcons = {
                emperor_death: '⚰️', emperor_succession: '🐉', emperor_ill: '🤒',
                war: '⚔️', disaster: '🌊', reform: '🔄',
                faction: '⚖️', economy: '💰',
              };
              const severityColors = {
                minor: 'text-gray-400', moderate: 'text-amber-400',
                major: 'text-orange-400', catastrophic: 'text-red-400',
              };
              const severityLabels = {
                major: { text: '重大', bg: 'bg-orange-900/40 text-orange-300' },
                catastrophic: { text: '剧变', bg: 'bg-red-900/50 text-red-300' },
              };
              const icon = typeIcons[evt.event_type] || '📢';
              const colorCls = severityColors[evt.severity] || 'text-amber-400';
              const label = severityLabels[evt.severity];

              return (
                <div key={i} className="flex items-start gap-2 text-sm font-serif leading-relaxed">
                  <span className="text-sm flex-shrink-0 mt-0.5">{icon}</span>
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className={`font-medium ${colorCls}`}>{evt.title || evt.event_type}</span>
                      {label && (
                        <span className={`text-xs ${label.bg} px-1.5 py-0.5 rounded`}>{label.text}</span>
                      )}
                    </div>
                    {evt.description && (
                      <p className="text-[var(--text-secondary)]">{fixQuotes(evt.description)}</p>
                    )}
                    {evt.protagonist_impact && (
                      <p className="text-[var(--text-muted)] text-xs">→ {fixQuotes(evt.protagonist_impact)}</p>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* 天下大事 — AI对王朝大事的文学化叙事展开 */}
      <EventSection icon="🌍" title="天下大事" events={narrative.national_events} color="orange" />

      {/* 朝局总览 — 天下大事的结果 */}
      {dynastyData && <WorldStatusSection dynasty={dynastyData} />}

      {/* 皇室近况 — 皇室人物状态（init回合跳过，第1回合无皇室动态） */}
      {!isInit && dynastyData && <RoyalStatusSection dynasty={dynastyData} />}

      {/* 家族动态 — 先展示发生了什么 */}
      <EventSection icon="🏘️" title="家族动态" events={narrative.family_events} color="emerald" showConsequences />

      {/* 家族评价 — 家族动态的结果 */}
      {familyData?.household?.family_summary && (
        <div>
          <SectionHeader icon="🏠" title="家族评价" color="teal" />
          <p className="text-sm font-serif text-[var(--text-secondary)] leading-relaxed ml-1">
            {fixQuotes(familyData.household.family_summary)}
          </p>
        </div>
      )}

      {narrative.npc_updates?.length > 0 && (
        <div>
          <SectionHeader icon="👥" title="人物动态" color="cyan" />
          <div className="space-y-1.5 ml-1">
            {narrative.npc_updates.map((npc, i) => (
              <p key={i} className="text-sm font-serif text-[var(--text-primary)] leading-relaxed">
                <span className="text-cyan-400 font-medium">{npc.name}</span>
                <span className="text-[var(--text-secondary)]">：{fixQuotes(npc.event)}</span>
              </p>
            ))}
          </div>
        </div>
      )}

      {/* 暗流涌动 = NPC自主行为 */}
      {entry.type === 'turn' && entry.data?.npc_action_narrative?.npc_actions?.length > 0 && (
        <div>
          <SectionHeader icon="🎭" title="暗流涌动" color="indigo" />
          <div className="space-y-2 ml-1">
            {entry.data.npc_action_narrative.npc_actions.map((act, i) => (
              <div key={i} className="text-sm font-serif leading-relaxed">
                <span className="text-indigo-400 font-medium">{act.name || act.npc_name}</span>
                <span className="text-[var(--text-secondary)]">：{fixQuotes(act.action_narrative || act.event || act.narrative || act.action)}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {allReasoning.length > 0 && <ReasoningSection messages={allReasoning} />}
    </div>
  );
}

// ═══════════════════════════════════════
// 朝局总览 — 使用 SectionHeader 统一格式
// ═══════════════════════════════════════

function WorldStatusSection({ dynasty }) {
  if (!dynasty) return null;
  const items = [
    ['朝堂', dynasty.court_status],
    ['经济', dynasty.economy_status],
    ['军情', dynasty.military_status],
    ['文化', dynasty.culture_status],
  ].filter(([, v]) => v);
  if (items.length === 0) return null;

  return (
    <div>
      <SectionHeader icon="📜" title="朝局总览" color="sky" />
      <div className="space-y-1.5 text-sm ml-1">
        {items.map(([label, val]) => (
          <div key={label}>
            <span className="text-sky-400/80 font-medium font-serif">{label}</span>
            <span className="text-[var(--text-muted)]"> · </span>
            <span className="text-[var(--text-secondary)] font-serif leading-relaxed">{ensurePeriod(val)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

// ═══════════════════════════════════════
// 皇室近况 — 使用 SectionHeader 统一格式
// 显示格式：身份 姓名（年龄·健康）+ 近况
// 太后/太皇太后采用与皇后一致的显示方式
// ═══════════════════════════════════════

function RoyalStatusSection({ dynasty }) {
  if (!dynasty) return null;
  const { emperor, empress, dowagers, heirs_status } = dynasty;

  const entries = [];
  if (emperor?.status) entries.push({ title: '皇帝', name: emperor.name, age: emperor.age, health: emperor.health, status: emperor.status, color: 'text-gold-400' });
  if (empress?.status) entries.push({ title: '皇后', name: empress.name, age: empress.age, health: empress.health, status: empress.status, color: 'text-pink-400' });
  // 太后/太皇太后 — 使用结构化字段
  // P2-fix: 过滤掉无实质内容的条目（如 dowager_info="无" 产生的空壳）
  (dowagers || []).forEach(d => {
    if (!d.is_deceased && !d.name && !d.age && d.ability == null && !d.personality) return;
    if (d.status || d.name) {
      entries.push({
        title: d.title,
        name: d.name || '',
        age: d.age,
        health: d.health,
        status: d.status,
        color: 'text-purple-400',
      });
    }
  });
  if (heirs_status) entries.push({ title: '皇嗣', name: '', status: heirs_status, color: 'text-cyan-400' });

  if (entries.length === 0) return null;

  return (
    <div>
      <SectionHeader icon="👑" title="皇室近况" color="amber" />
      <div className="space-y-1.5 text-sm font-serif ml-1">
        {entries.map((e, i) => (
          <div key={i}>
            <span className={`${e.color} font-medium`}>{e.title}</span>
            {e.name && <span className={e.color}> {e.name}</span>}
            {e.age && <span className="text-[var(--text-muted)]">（{e.age}岁{e.health != null ? ` · 健康${e.health}` : ''}）</span>}
            {e.status && <p className="text-sm text-[var(--text-secondary)] font-serif leading-relaxed mt-0.5">{ensurePeriod(e.status)}</p>}
          </div>
        ))}
      </div>
    </div>
  );
}

// ═══════════════════════════════════════
// 解析属性变化
// ═══════════════════════════════════════

function parseAllResults(turnData) {
  const rawStatChanges = turnData?.stat_changes || {};
  const messages = turnData?.messages || [];
  const allStatChanges = {};
  for (const [key, info] of Object.entries(rawStatChanges)) {
    if (info.delta !== 0) allStatChanges[key] = { ...info };
  }
  const statChangePattern = /^(容貌|外貌|智慧|统率|武力|世故|名声|权势|健康)\s*([+\-]\d+)\s*(?:\((.+?)\))?$/;
  const propertyMessages = [], filteredMessages = [];
  const usedIdx = new Set();
  for (let i = 0; i < messages.length; i++) {
    const msg = messages[i];
    if (msg.includes('📊 产业') || msg.includes('💰 产业')) { propertyMessages.push(msg); usedIdx.add(i); continue; }
    if (msg.includes('季度收支') || (msg.includes('入账') && msg.includes('支出') && msg.includes('两'))) { usedIdx.add(i); continue; }
    const m = msg.match(statChangePattern);
    if (m) {
      const ek = STAT_CN_TO_KEY[m[1]];
      if (ek && !allStatChanges[ek]) allStatChanges[ek] = { delta: parseInt(m[2]), reason: m[3] || '' };
      usedIdx.add(i); continue;
    }
    const parts = msg.split(/\s+(?=(?:容貌|外貌|智慧|统率|武力|世故|名声|权势|健康)\s*[+\-])/);
    if (parts.length > 1) {
      let ok = true;
      parts.forEach(p => { const mm = p.trim().match(statChangePattern); if (mm) { const ek = STAT_CN_TO_KEY[mm[1]]; if (ek && !allStatChanges[ek]) allStatChanges[ek] = { delta: parseInt(mm[2]), reason: mm[3] || '' }; } else ok = false; });
      if (ok) { usedIdx.add(i); continue; }
    }
  }
  for (let i = 0; i < messages.length; i++) { if (!usedIdx.has(i)) filteredMessages.push(messages[i]); }
  return { allStatChanges, propertyMessages, filteredMessages };
}

// ═══════════════════════════════════════
// 玩家选择显示（#10: 含引导语 + 未选选项折叠）
// ═══════════════════════════════════════

function PlayerChoiceDisplay({ input, optionTitles, optionsFull, optionsContext }) {
  const [showOthers, setShowOthers] = useState(false);

  let displayText = input;
  const selectedDetails = [];
  const unselectedOptions = [];

  if (optionTitles && Object.keys(optionTitles).length > 0) {
    const mainPart = input.split('，')[0];
    const extra = input.includes('，') ? input.substring(input.indexOf('，') + 1) : '';
    const labels = mainPart.split(/[+＋]/).map(s => s.trim()).filter(Boolean);
    displayText = labels.map(l => { const t = optionTitles[l]; return t ? `${l} ${t}` : l; }).join(' + ');
    if (extra) displayText += `，${extra}`;

    if (optionsFull) {
      const selectedSet = new Set(labels);
      labels.forEach(l => { const o = optionsFull.find(x => x.label === l); if (o?.description) selectedDetails.push(o); });
      // #10: 未选 = 所有不在 selectedSet 中的选项（含主选项、子选项）
      optionsFull.forEach(o => {
        if (!selectedSet.has(o.label)) unselectedOptions.push(o);
      });
    }
  }

  return (
    <div className="mb-2 space-y-2">
      {/* #10: 选项引导语 — 叙事过渡段落，不折叠 */}
      {optionsContext && (
        <p className="text-sm text-[var(--text-secondary)] font-serif italic leading-relaxed">
          {fixQuotes(optionsContext)}
        </p>
      )}

      {/* 玩家选择 */}
      <div className="flex items-start gap-2">
        <span className="text-gold-500 text-xs mt-0.5">▸</span>
        <span className="text-gold-400/80 text-sm font-serif">选择了 {displayText}</span>
      </div>

      {/* 已选选项详情 */}
      {selectedDetails.length > 0 && (
        <div className="ml-5 mt-1 space-y-1">
          {selectedDetails.map(opt => {
            const isSub = opt.is_sub_option || (opt.label && opt.label.includes('-'));
            return (
              <div key={opt.label} className={`text-xs font-serif leading-relaxed pl-2 border-l ${isSub ? 'ml-3 border-gold-600/10' : 'border-gold-600/20'}`}>
                <span className={`${isSub ? 'text-gold-400/40' : 'text-gold-400/60'}`}>{opt.label}</span>
                {opt.title && <span className="text-[var(--text-secondary)]">{' '}{opt.title}</span>}
                {opt.description && <div className="mt-0.5"><RichOptionText text={opt.description} /></div>}
                {(opt.risk || opt.reward) && !(opt.description?.includes('⚠') || opt.description?.includes('✦')) && (
                  <div className="flex gap-3 mt-0.5">
                    {opt.reward && <span className="text-emerald-400/80">✦ {opt.reward}</span>}
                    {opt.risk && <span className="text-yellow-500/80">⚠ {opt.risk}</span>}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* #10: 未选择的选项 — 默认折叠 */}
      {unselectedOptions.length > 0 && (
        <div className="ml-5">
          <button
            onClick={() => setShowOthers(v => !v)}
            className="text-[10px] text-[var(--text-muted)] hover:text-[var(--text-secondary)] transition-colors"
          >
            {showOthers ? '▾ 收起其它选项' : '▸ 其它可选项'}
          </button>
          {showOthers && (
            <div className="mt-1 space-y-1 opacity-50">
              {unselectedOptions.map(opt => {
                const isSub = opt.is_sub_option || (opt.label && /^[A-Z]-\d/.test(opt.label));
                return (
                  <div key={opt.label} className={`text-xs font-serif leading-relaxed pl-2 border-l border-[var(--border-subtle)] ${isSub ? 'ml-4' : ''}`}>
                    <span className="text-gold-400/60">{opt.label}</span>
                    {opt.title && <span className="text-[var(--text-secondary)]">{' '}{opt.title}</span>}
                    {opt.description && <div className="mt-0.5"><RichOptionText text={opt.description} /></div>}
                    {(opt.risk || opt.reward) && !(opt.description?.includes('⚠') || opt.description?.includes('✦')) && (
                      <div className="flex gap-3 mt-0.5">
                        {opt.reward && <span className="text-emerald-400/80">✦ {opt.reward}</span>}
                        {opt.risk && <span className="text-yellow-500/80">⚠ {opt.risk}</span>}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function RichOptionText({ text }) {
  if (!text) return null;
  const parts = fixQuotes(text).split(/(💰[^✦⚠|｜]*|✦[^💰⚠|｜]*|⚠[^💰✦|｜]*|[|｜])/g);
  return <span className="whitespace-pre-wrap">{parts.map((p, i) => {
    if (!p) return null;
    if (p.startsWith('💰')) return <span key={i} className="text-gold-400">{p}</span>;
    if (p.startsWith('✦')) return <span key={i} className="text-emerald-400">{p}</span>;
    if (p.startsWith('⚠')) return <span key={i} className="text-yellow-500">{p}</span>;
    if (p === '|' || p === '｜') return <span key={i} className="text-[var(--text-muted)]"> · </span>;
    return <span key={i}>{p}</span>;
  })}</span>;
}

function StatChangesDisplay({ statChanges }) {
  const entries = Object.entries(statChanges).filter(([, i]) => i.delta !== 0);
  if (!entries.length) return null;
  const byReason = {};
  entries.forEach(([k, i]) => { const r = i.reason || ''; if (!byReason[r]) byReason[r] = []; byReason[r].push({ key: k, ...i }); });
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs px-1">
      {Object.entries(byReason).map(([reason, items]) => (
        <span key={reason || 'no'} className="inline-flex items-center gap-1 flex-wrap">
          {items.map((it, i) => <span key={it.key} className={`font-medium ${it.delta > 0 ? 'text-emerald-400' : 'text-vermillion-400'}`}>{i > 0 && ' '}{STAT_LABELS[it.key] || it.key} {it.delta > 0 ? '+' : ''}{it.delta}</span>)}
          {reason && <span className="text-[var(--text-muted)]">（{reason}）</span>}
        </span>
      ))}
    </div>
  );
}

// ═══════════════════════════════════════
// 季度结算 — 保持原有浅色风格
// ═══════════════════════════════════════

function QuarterlyBreakdown({ data, oneTimeExpenses }) {
  const t = data.totals;
  if (!t) return null;
  const onetimeItems = oneTimeExpenses || [];
  return (
    <div className="bg-[var(--bg-card)]/40 border border-[var(--border-subtle)] rounded-lg p-3">
      <div className="text-xs text-gold-400/80 font-medium mb-2">📊 季度结算</div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
        <span className="text-[var(--text-secondary)]">入账 <span className="text-emerald-400">{t.quarterly_income}两</span></span>
        <span className="text-[var(--text-secondary)]">支出 <span className="text-vermillion-400">{t.quarterly_regular_expense}两</span></span>
        {(t.quarterly_one_time || 0) > 0 && (
          <span className="text-[var(--text-secondary)]">额外一次性支出 <span className="text-yellow-400">{t.quarterly_one_time}两</span>
            {onetimeItems.length > 0 && <span className="text-[var(--text-muted)]">（{onetimeItems.map(e => `${e.label}${Math.round(e.amount)}`).join('、')}）</span>}
          </span>
        )}
        {(t.other_adjustment || t.property_adjustment || 0) !== 0 && (
          <span className="text-[var(--text-secondary)]">其它 <span className={(t.other_adjustment || t.property_adjustment) > 0 ? 'text-emerald-400' : 'text-vermillion-400'}>{(t.other_adjustment || t.property_adjustment) > 0 ? '+' : ''}{t.other_adjustment || t.property_adjustment}两</span></span>
        )}
        <span className="text-[var(--text-secondary)]">本季 <span className={t.net_change >= 0 ? 'text-emerald-400 font-medium' : 'text-vermillion-400 font-medium'}>{t.net_change >= 0 ? '+' : ''}{t.net_change}两</span></span>
      </div>
      {(data.income_items?.length > 0) && <div className="text-[10px] text-[var(--text-muted)] mt-1.5">入账明细：{data.income_items.map(i => { const [n, a] = Array.isArray(i) ? i : [i.label || i.name, i.amount || i.amt]; return `${n}${a}`; }).join('、')}</div>}
      {(data.expense_items?.length > 0) && <div className="text-[10px] text-[var(--text-muted)] mt-0.5">支出明细：{data.expense_items.map(i => { const [n, a] = Array.isArray(i) ? i : [i.label || i.name, i.amount || i.amt]; return `${n}${a}`; }).join('、')}</div>}
    </div>
  );
}

// 下季预估 — 虚线边框（预测感）
function QuarterlyForecast({ data, currentQuarterly }) {
  const { quarterly_income: qi, quarterly_expense: qe, quarterly_net: qn, income_items = [], expense_items: rawExpItems = [] } = data;
  if (!qi && !qe) return null;
  const expItems = [...(rawExpItems.length > 0 ? rawExpItems : currentQuarterly?.expense_items || [])];
  if (expItems.length > 0 && qe) {
    const sum = expItems.reduce((s, i) => s + Number(Array.isArray(i) ? i[1] : (i.amount || i.amt || 0)), 0);
    const diff = Math.round((qe - sum) * 10) / 10;
    if (diff > 0.5) expItems.push({ label: '其它', amount: diff });
  }
  return (
    <div className="border border-dashed border-[var(--border-subtle)]/60 rounded-lg p-2.5 bg-[var(--bg-card)]/10">
      <div className="text-xs text-sky-400/80 font-medium mb-2">📈 下季预估</div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
        <span className="text-[var(--text-secondary)]">入账 <span className="text-emerald-400/70">{qi}两</span></span>
        <span className="text-[var(--text-secondary)]">支出 <span className="text-vermillion-400/70">{qe}两</span></span>
        <span className="text-[var(--text-secondary)]">预估 <span className={qn >= 0 ? 'text-emerald-400/70' : 'text-vermillion-400/70'}>{qn >= 0 ? '+' : ''}{qn}两</span></span>
      </div>
      {income_items.length > 0 && <div className="text-[10px] text-[var(--text-muted)] mt-1">收入构成：{income_items.map(i => { const [n, a] = Array.isArray(i) ? i : [i.label, i.amount]; return `${n}${a}`; }).join('、')}</div>}
      {expItems.length > 0 && <div className="text-[10px] text-[var(--text-muted)] mt-0.5">支出构成：{expItems.map(i => { const [n, a] = Array.isArray(i) ? i : [i.label || i.name, i.amount || i.amt]; return `${n}${a}`; }).join('、')}</div>}
    </div>
  );
}

// ═══════════════════════════════════════
// 局势推演
// ═══════════════════════════════════════

function ReasoningSection({ messages }) {
  if (!messages.length) return null;
  return (
    <div>
      <SectionHeader icon="🔮" title="局势推演" color="purple" />
      <div className="space-y-1 ml-1">
        {messages.map((msg, i) => {
          if (!msg) return null;
          return fixQuotes(msg).split('\n').filter(l => l.trim()).map((line, j) => {
            const tr = line.trim();
            const isDesc = tr.startsWith('└─') || tr.startsWith('└─');
            let cc = 'text-[var(--text-secondary)]';
            // 不同剧情线类型用不同颜色，视觉和谐
            if (tr.includes('新剧情线') || tr.includes('新分支')) cc = 'text-cyan-400';
            else if (tr.includes('📖') || tr.includes('剧情线推进') || tr.includes('剧情线完结')) cc = 'text-teal-400';
            else if (tr.includes('🔮')) cc = 'text-purple-300';
            else if (tr.includes('🏛️')) cc = 'text-sky-400';
            else if (tr.includes('💀')) cc = 'text-vermillion-400';
            else if (isDesc) cc = 'text-[var(--text-muted)]';
            return <p key={`${i}-${j}`} className={`text-sm font-serif leading-relaxed ${cc} ${isDesc ? 'ml-3' : ''}`}>{tr}</p>;
          });
        })}
      </div>
    </div>
  );
}

// ═══════════════════════════════════════
// 通用组件
// ═══════════════════════════════════════

function SectionHeader({ icon, title, color, subtitle }) {
  const colorMap = {
    orange: 'text-orange-400 border-orange-600/30',
    yellow: 'text-yellow-500 border-yellow-600/30',
    rose: 'text-rose-400 border-rose-600/30',
    amber: 'text-amber-400 border-amber-600/30',
    sky: 'text-sky-400 border-sky-600/30',
    emerald: 'text-emerald-500 border-emerald-600/30',
    purple: 'text-purple-400 border-purple-600/30',
    teal: 'text-teal-400 border-teal-600/30',
    cyan: 'text-cyan-400 border-cyan-600/30',
    indigo: 'text-indigo-400 border-indigo-600/30',
    pink: 'text-pink-400 border-pink-600/30',
    // legacy aliases
    gold: 'text-sky-400 border-sky-600/30',
    magenta: 'text-purple-400 border-purple-600/30',
  };
  const c = colorMap[color] || colorMap.yellow;
  return (
    <div className={`flex items-center gap-2 mb-2 pb-1 border-b ${c.split(' ')[1]}`}>
      <span className="text-sm">{icon}</span>
      <span className={`text-xs font-medium tracking-wide ${c.split(' ')[0]}`}>{title}</span>
      {subtitle && <span className="text-[10px] text-[var(--text-muted)]">— {subtitle}</span>}
    </div>
  );
}

function EventSection({ icon, title, events, color, showConsequences }) {
  if (!events?.length) return null;
  return (
    <div>
      <SectionHeader icon={icon} title={title} color={color} />
      <div className="space-y-3 ml-1">
        {events.map((evt, i) => (
          <div key={i}>
            <p className="text-sm font-serif font-medium text-[var(--text-primary)]">{evt.title}</p>
            <p className="text-sm font-serif text-[var(--text-secondary)] leading-relaxed mt-0.5">{fixQuotes(evt.description)}</p>
            {showConsequences && evt.consequences && <p className="text-xs text-[var(--text-muted)] mt-0.5">→ {fixQuotes(evt.consequences)}</p>}
          </div>
        ))}
      </div>
    </div>
  );
}
