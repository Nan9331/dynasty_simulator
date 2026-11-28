export default function TopBar({ meta, protagonist, onSave, onExit }) {
  if (!meta || !protagonist) return null;

  const healthColor = protagonist.health >= 60 ? 'text-emerald-400'
    : protagonist.health >= 30 ? 'text-yellow-400' : 'text-vermillion-400';

  return (
    <header className="flex items-center gap-2 px-4 py-2 bg-[var(--bg-secondary)] border-b border-[var(--border-subtle)] shrink-0">
      {/* Dynasty / Era */}
      <div className="flex items-center gap-2 mr-auto">
        <span className="text-lg">🏯</span>
        <span className="font-serif text-gold-400 text-sm md:text-base font-semibold tracking-wide">
          {meta.title}
        </span>
        <span className="text-[var(--text-muted)] text-xs md:text-sm">
          第{meta.current_turn}回合
        </span>
      </div>

      {/* Stats */}
      <div className="hidden sm:flex items-center gap-4 text-xs md:text-sm">
        <span className="text-gold-400" title="银两">
          💰 {protagonist.silver.toFixed(1)}两
        </span>
        <span className={healthColor} title="健康">
          ❤️ {protagonist.health}
        </span>
        <span className="text-[var(--text-secondary)]" title={protagonist.career_rank}>
          📋 {protagonist.career_rank}
        </span>
      </div>

      {/* Actions */}
      <div className="flex items-center gap-1 ml-3">
        <button
          onClick={onSave}
          className="px-2.5 py-1.5 text-xs text-[var(--text-secondary)] hover:text-gold-400
                     bg-[var(--bg-panel)] rounded border border-[var(--border-subtle)]
                     hover:border-gold-600/40 transition-colors"
          title="存档管理"
        >
          💾
        </button>
        <button
          onClick={onExit}
          className="px-2.5 py-1.5 text-xs text-[var(--text-secondary)] hover:text-vermillion-400
                     bg-[var(--bg-panel)] rounded border border-[var(--border-subtle)]
                     hover:border-vermillion-600/40 transition-colors"
          title="返回主菜单"
        >
          ✕
        </button>
      </div>
    </header>
  );
}
