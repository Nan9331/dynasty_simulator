import { useState, useEffect } from 'react';
import { gameApi } from '../api/gameApi';

export default function SuccessionDialog({ cause, onExecute, onDismiss }) {
  const [candidates, setCandidates] = useState([]);
  const [selected, setSelected] = useState(null);
  const [loading, setLoading] = useState(true);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    loadCandidates();
  }, []);

  const loadCandidates = async () => {
    try {
      const res = await gameApi.getHeirCandidates();
      setCandidates(res.candidates || []);
      if (res.candidates?.length === 1) {
        setSelected(res.candidates[0]);
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleConfirm = async () => {
    if (!selected) return;
    setConfirming(true);
    try {
      await onExecute(selected.child_id, cause);
    } catch (e) {
      setError(e.message);
      setConfirming(false);
    }
  };

  const causeText = cause === 'death' ? '主角已故' : '禅让退位';
  const causeIcon = cause === 'death' ? '⚰️' : '👑';

  return (
    <div className="fixed inset-0 z-30 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-[var(--bg-secondary)] border border-vermillion-700/40 rounded-xl shadow-2xl w-full max-w-lg">
        {/* Header */}
        <div className="px-5 py-4 border-b border-[var(--border-subtle)] text-center">
          <span className="text-3xl">{causeIcon}</span>
          <h2 className="font-serif text-vermillion-300 text-xl mt-2">{causeText}</h2>
          <p className="text-sm text-[var(--text-secondary)] mt-1">
            家族必须选择新的掌权者
          </p>
        </div>

        {/* Content */}
        <div className="p-5">
          {loading ? (
            <div className="text-center py-8 text-[var(--text-muted)]">加载候选人…</div>
          ) : error ? (
            <div className="text-center py-8 text-vermillion-400">{error}</div>
          ) : candidates.length === 0 ? (
            <div className="text-center py-8">
              <p className="text-vermillion-400 font-serif text-lg">无合格继承人</p>
              <p className="text-[var(--text-muted)] text-sm mt-2">家族绝嗣，游戏结束</p>
              <button
                onClick={onDismiss}
                className="mt-4 px-6 py-2 bg-[var(--bg-panel)] border border-[var(--border-subtle)] rounded-lg
                           text-sm text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              >
                返回
              </button>
            </div>
          ) : (
            <>
              <div className="space-y-2 mb-4 max-h-64 overflow-y-auto">
                {candidates.map((c, idx) => (
                  <button
                    key={c.child_id}
                    onClick={() => setSelected(c)}
                    className={`w-full text-left p-3 rounded-lg border transition-all
                      ${selected?.child_id === c.child_id
                        ? 'border-gold-500 bg-gold-900/20'
                        : 'border-[var(--border-subtle)] bg-[var(--bg-card)]/60 hover:border-gold-600/30'
                      }`}
                  >
                    <div className="flex items-center justify-between">
                      <div>
                        <span className="text-sm font-medium text-[var(--text-primary)]">
                          {idx + 1}. {c.name}
                        </span>
                        <span className="text-xs text-[var(--text-muted)] ml-2">
                          {c.sex} · {c.age}岁 · {c.is_legitimate ? '嫡' : '庶'}
                        </span>
                      </div>
                      <span className="text-xs text-gold-400">
                        评分 {c.score?.toFixed?.(1) || '—'}
                      </span>
                    </div>
                    {c.reason && (
                      <p className="text-xs text-[var(--text-secondary)] mt-1">{c.reason}</p>
                    )}
                  </button>
                ))}
              </div>

              <div className="flex gap-2">
                <button
                  onClick={handleConfirm}
                  disabled={!selected || confirming}
                  className="flex-1 px-4 py-2.5 bg-gold-700/40 border border-gold-600/40 text-gold-300 text-sm rounded-lg
                             hover:bg-gold-700/60 transition-colors disabled:opacity-40 font-serif"
                >
                  {confirming ? '正在传位…' : `传位给 ${selected?.name || '…'}`}
                </button>
                {cause !== 'death' && (
                  <button
                    onClick={onDismiss}
                    className="px-4 py-2.5 bg-[var(--bg-panel)] border border-[var(--border-subtle)] text-[var(--text-secondary)]
                               text-sm rounded-lg hover:text-[var(--text-primary)] transition-colors"
                  >
                    取消
                  </button>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
