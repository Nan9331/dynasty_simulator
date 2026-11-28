import { useState, useCallback } from 'react';

// Rich text rendering for option descriptions
function RichOptionDesc({ text }) {
  if (!text) return null;
  // Split by special markers and render with colors
  // Patterns: 💰金额 ✦好处 ⚠风险 | or ｜ as separators
  const parts = text.split(/(💰[^✦⚠|｜]*|✦[^💰⚠|｜]*|⚠[^💰✦|｜]*|[|｜])/g);
  return (
    <span className="whitespace-pre-wrap">
      {parts.map((part, i) => {
        if (!part) return null;
        if (part.startsWith('💰')) return <span key={i} className="text-gold-400">{part}</span>;
        if (part.startsWith('✦')) return <span key={i} className="text-emerald-400">{part}</span>;
        if (part.startsWith('⚠')) return <span key={i} className="text-yellow-500">{part}</span>;
        if (part === '|' || part === '｜') return <span key={i} className="text-[var(--text-muted)]"> · </span>;
        return <span key={i}>{part}</span>;
      })}
    </span>
  );
}

/**
 * 选项面板 — 玩家行动区
 * 
 * 简化交互：
 * - 点击选项 → 高亮选中（再次点击取消）
 * - 再点击另一个选项 → 自动加入多选
 * - "确认执行"按钮提交
 * - 输入框可填自由指令，与选项组合
 */
export default function OptionsPanel({ options, onSubmit, loading, fullscreen }) {
  const [selected, setSelected] = useState(new Set());
  const [freeText, setFreeText] = useState('');

  const optionsList = options?.options || [];
  const optionsContext = options?.options_context || '';

  const labelTitleMap = {};
  optionsList.forEach(o => { labelTitleMap[o.label] = o.title; });

  // #1: 所有点击都是加选/取消选，无需多选按钮
  const handleOptionClick = useCallback((label) => {
    if (loading) return;
    setSelected(prev => {
      const next = new Set(prev);
      if (next.has(label)) next.delete(label);
      else next.add(label);
      return next;
    });
  }, [loading]);

  const handleSubmit = useCallback(() => {
    const parts = [];
    if (selected.size > 0) {
      parts.push(Array.from(selected).sort().join('+'));
    }
    const extra = freeText.trim();
    if (extra) parts.push(extra);
    if (parts.length === 0) return;

    const submissionText = parts.join('，');
    const optionTitles = {};
    selected.forEach(label => {
      const opt = optionsList.find(o => o.label === label);
      if (opt) optionTitles[label] = opt.title;
    });

    onSubmit(submissionText, optionTitles, optionsList, optionsContext);
    setSelected(new Set());
    setFreeText('');
  }, [selected, freeText, onSubmit, optionsList, optionsContext]);

  const handleKeyDown = useCallback((e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  }, [handleSubmit]);

  const mainOptions = optionsList.filter(o => !o.is_sub_option);
  const subOptionsMap = {};
  optionsList.filter(o => o.is_sub_option).forEach(o => {
    const parent = o.parent_label || o.label.split('-')[0];
    if (!subOptionsMap[parent]) subOptionsMap[parent] = [];
    subOptionsMap[parent].push(o);
  });

  const hasSelection = selected.size > 0;
  const hasFreeText = freeText.trim().length > 0;
  const canSubmit = hasSelection || hasFreeText;

  // #2: 显示已选内容（选项标题 + 自由指令）
  const buildSelectionDisplay = () => {
    const parts = [];
    if (hasSelection) {
      const labels = Array.from(selected).sort();
      parts.push(labels.map(l => {
        const title = labelTitleMap[l];
        return title ? `${l} ${title}` : l;
      }).join(' + '));
    }
    if (hasFreeText) {
      parts.push(`💬 ${freeText.trim()}`);
    }
    return parts.join(' + ');
  };

  return (
    <div className={`border-t border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-4 py-3
      ${fullscreen ? 'flex flex-col h-full' : ''}`}>
      {optionsContext && (
        <p className="text-xs text-[var(--text-secondary)] font-serif italic mb-2 leading-relaxed shrink-0">
          {optionsContext}
        </p>
      )}

      {/* 已选状态栏 */}
      {canSubmit && (
        <div className="flex items-start gap-2 mb-2 min-h-[28px] shrink-0">
          <span className="text-xs text-gold-400 leading-relaxed flex-1 min-w-0">
            已选：{buildSelectionDisplay()}
          </span>
          <button
            onClick={() => { setSelected(new Set()); setFreeText(''); }}
            className="px-2 py-1 text-xs text-[var(--text-muted)] hover:text-[var(--text-secondary)] shrink-0"
          >
            取消
          </button>
        </div>
      )}

      {/* 选项卡片 */}
      {mainOptions.length > 0 && (
        <div className={`space-y-2 mb-2 overflow-y-auto pr-1 ${fullscreen ? 'flex-1 min-h-0' : 'max-h-[45vh]'}`}>
          {mainOptions.map(opt => {
            const hasSubs = subOptionsMap[opt.label]?.length > 0;
            return (
              <div key={opt.label}>
                <button
                  onClick={() => handleOptionClick(opt.label)}
                  disabled={loading}
                  className={`option-card w-full text-left px-3 py-2 rounded-lg border text-sm
                    transition-all disabled:opacity-40
                    ${selected.has(opt.label)
                      ? 'selected border-gold-500 bg-gold-900/30 ring-1 ring-gold-500/30'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-card)] hover:border-gold-600/40'
                    }`}
                >
                  <div className="flex items-baseline gap-2">
                    <span className={`text-xs shrink-0 ${selected.has(opt.label) ? 'text-gold-400' : 'text-[var(--text-muted)]'}`}>
                      {selected.has(opt.label) ? '☑' : '☐'}
                    </span>
                    <span className="text-vermillion-400 font-bold text-sm shrink-0">{opt.label}</span>
                    <span className="font-serif font-medium text-[var(--text-primary)]">{opt.title}</span>
                  </div>
                  {opt.description && (
                    <p className="text-xs text-[var(--text-secondary)] mt-0.5 leading-relaxed ml-5">{opt.description}</p>
                  )}
                  {(opt.risk || opt.reward) && (
                    <div className="flex gap-3 mt-1 text-xs ml-5">
                      {opt.risk && <span className="text-yellow-500/70">⚠ {opt.risk}</span>}
                      {opt.reward && <span className="text-emerald-500/70">✦ {opt.reward}</span>}
                    </div>
                  )}
                </button>
                {hasSubs && (
                  <div className="ml-5 mt-1.5 space-y-1.5 border-l-2 border-[var(--border-subtle)] pl-3">
                    {subOptionsMap[opt.label].map(sub => (
                      <button
                        key={sub.label}
                        onClick={() => handleOptionClick(sub.label)}
                        disabled={loading}
                        className={`option-card w-full text-left px-2.5 py-2 rounded border text-xs
                          transition-all disabled:opacity-40
                          ${selected.has(sub.label)
                            ? 'selected border-gold-500 bg-gold-900/30 ring-1 ring-gold-500/30'
                            : 'border-[var(--border-subtle)] bg-[var(--bg-panel)]/50 hover:border-gold-600/30'
                          }`}
                      >
                        <div className="flex items-baseline gap-1.5 mb-0.5">
                          <span className={`${selected.has(sub.label) ? 'text-gold-400' : 'text-[var(--text-muted)]'}`}>
                            {selected.has(sub.label) ? '☑' : '☐'}
                          </span>
                          <span className="text-vermillion-400 font-bold shrink-0">{sub.label}</span>
                          <span className="text-[var(--text-primary)] font-medium">{sub.title}</span>
                        </div>
                        {sub.description && (
                          <div className="text-[var(--text-secondary)] leading-relaxed ml-4">
                            <RichOptionDesc text={sub.description} />
                          </div>
                        )}
                        {(sub.risk || sub.reward) && !(sub.description && (sub.description.includes('⚠') || sub.description.includes('✦'))) && (
                          <div className="flex gap-3 mt-0.5 text-[11px] ml-4">
                            {sub.risk && <span className="text-yellow-500/70">⚠ {sub.risk}</span>}
                            {sub.reward && <span className="text-emerald-500/70">✦ {sub.reward}</span>}
                          </div>
                        )}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* 自由输入 + 提交 */}
      <div className="flex gap-2 shrink-0">
        <input
          type="text"
          value={freeText}
          onChange={(e) => setFreeText(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={
            hasSelection
              ? '可附加自由指令（如"婚礼从简"），回车确认执行'
              : '输入自由行动指令…'
          }
          disabled={loading}
          className="flex-1 px-3 py-2 bg-[var(--bg-panel)] border border-[var(--border-subtle)] rounded-lg
                     text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)]
                     focus:outline-none focus:border-gold-600/50 transition-colors disabled:opacity-40"
        />
        <button
          onClick={handleSubmit}
          disabled={loading || !canSubmit}
          className="px-4 py-2 bg-gold-700/40 border border-gold-600/40 text-gold-300 text-sm rounded-lg
                     hover:bg-gold-700/60 transition-colors disabled:opacity-30
                     font-medium shrink-0"
        >
          确认执行
        </button>
      </div>

      {/* 提示文案 */}
      <p className="text-[10px] text-[var(--text-muted)] mt-1.5 leading-relaxed shrink-0">
        点击选项高亮选中（可单选或多选） · 点击「确认执行」提交 · 输入框可填自由指令并与选项组合
      </p>
    </div>
  );
}
