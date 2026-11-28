import { useState, useEffect } from 'react';
import { savesApi } from '../api/gameApi';

export default function StartScreen({ hasGame, onNewGame, onContinue, onLoadSave, loading }) {
  const [showSaves, setShowSaves] = useState(false);
  const [saves, setSaves] = useState([]);

  const loadSaves = async () => {
    try {
      const res = await savesApi.list();
      setSaves(res.saves || []);
    } catch (e) {
      console.error(e);
    }
  };

  return (
    <div className="min-h-screen flex flex-col items-center justify-center px-4">
      {/* Title */}
      <div className="text-center mb-8 md:mb-12">
        <h1 className="font-serif text-3xl sm:text-5xl md:text-6xl text-gold-400 mb-3 tracking-wider">
          架空古代家族模拟器
        </h1>
        <p className="text-[var(--text-secondary)] font-serif text-base sm:text-xl tracking-widest">
          女尊男卑 · 世代经营
        </p>
        <div className="mt-4 w-32 h-px bg-gradient-to-r from-transparent via-gold-600 to-transparent mx-auto" />
      </div>

      {/* Menu */}
      <div className="flex flex-col gap-3 w-full max-w-72">
        {hasGame && (
          <button
            onClick={onContinue}
            disabled={loading}
            className="px-6 py-3.5 bg-gold-700/30 border border-gold-600/50 text-gold-300 rounded-lg
                       font-serif text-lg tracking-wider hover:bg-gold-700/50 hover:border-gold-500
                       transition-all disabled:opacity-50"
          >
            继续游戏
          </button>
        )}
        <button
          onClick={onNewGame}
          disabled={loading}
          className="px-6 py-3.5 bg-vermillion-800/30 border border-vermillion-600/40 text-vermillion-300 rounded-lg
                     font-serif text-lg tracking-wider hover:bg-vermillion-800/50 hover:border-vermillion-500
                     transition-all disabled:opacity-50"
        >
          新的传奇
        </button>
        <button
          onClick={() => { setShowSaves(!showSaves); if (!showSaves) loadSaves(); }}
          disabled={loading}
          className="px-6 py-3.5 bg-[var(--bg-panel)]/50 border border-[var(--border-subtle)] text-[var(--text-secondary)] rounded-lg
                     font-serif text-lg tracking-wider hover:bg-[var(--bg-panel)] hover:text-[var(--text-primary)]
                     transition-all disabled:opacity-50"
        >
          读取存档
        </button>
      </div>

      {/* Save list */}
      {showSaves && (
        <div className="mt-6 w-full max-w-96 max-h-72 overflow-y-auto bg-[var(--bg-secondary)] border border-[var(--border-subtle)] rounded-lg p-4">
          {saves.length === 0 ? (
            <p className="text-[var(--text-muted)] text-center text-sm">暂无存档</p>
          ) : (
            saves.map(s => (
              <button
                key={s.name}
                onClick={() => onLoadSave(s.name)}
                className="w-full text-left px-3 py-2.5 rounded hover:bg-[var(--bg-panel)] transition-colors
                           border-b border-[var(--border-subtle)] last:border-0"
              >
                <div className="text-sm text-[var(--text-primary)]">{s.name}</div>
                <div className="text-xs text-[var(--text-muted)] mt-0.5">
                  {s.size_kb} KB · {new Date(s.modified).toLocaleString('zh-CN')}
                </div>
              </button>
            ))
          )}
        </div>
      )}

      {/* Footer */}
      <p className="mt-16 text-xs text-[var(--text-muted)]">
        基于 DeepSeek API 的文字 RPG 引擎
      </p>
    </div>
  );
}
