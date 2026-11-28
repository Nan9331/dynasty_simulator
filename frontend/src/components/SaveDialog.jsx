import { useState, useEffect } from 'react';
import { savesApi } from '../api/gameApi';

export default function SaveDialog({ onSave, onLoad, onClose, gameState }) {
  const [saves, setSaves] = useState([]);
  const [saveName, setSaveName] = useState('');
  const [message, setMessage] = useState('');
  const [renamingIdx, setRenamingIdx] = useState(-1);
  const [renameValue, setRenameValue] = useState('');

  // P4-B fix#7: 智能提示文本
  const smartHint = (() => {
    const parts = [];
    if (gameState?.meta?.dynasty_name) parts.push(gameState.meta.dynasty_name);
    if (gameState?.meta?.era_name && gameState?.meta?.current_year_display) {
      parts.push(gameState.meta.era_name + gameState.meta.current_year_display);
    } else if (gameState?.meta?.era_name) {
      parts.push(gameState.meta.era_name);
    }
    if (gameState?.protagonist?.name) parts.push(gameState.protagonist.name);
    if (parts.length > 0) return `不填写则自动命名为「${parts.join('_')}_…」`;
    return '不填写则自动按时间命名';
  })();

  useEffect(() => {
    loadSaves();
  }, []);

  const loadSaves = async () => {
    try {
      const res = await savesApi.list();
      setSaves(res.saves || []);
    } catch (e) {
      setMessage(`加载失败：${e.message}`);
    }
  };

  const handleSave = async () => {
    try {
      const res = await onSave(saveName || undefined);
      setMessage(res.message);
      setSaveName('');
      loadSaves();
    } catch (e) {
      setMessage(`存档失败：${e.message}`);
    }
  };

  const handleOverwrite = async (name) => {
    if (!confirm(`确定覆盖存档「${name}」？`)) return;
    try {
      await onSave(name);
      setMessage(`已覆盖存档「${name}」`);
      loadSaves();
    } catch (e) {
      setMessage(`覆盖失败：${e.message}`);
    }
  };

  const handleLoad = async (name) => {
    try {
      await onLoad(name);
      onClose();
    } catch (e) {
      setMessage(`读档失败：${e.message}`);
    }
  };

  const handleDelete = async (name) => {
    if (!confirm(`确定删除存档「${name}」？`)) return;
    try {
      await savesApi.remove(name);
      setMessage(`已删除存档「${name}」`);
      loadSaves();
    } catch (e) {
      setMessage(`删除失败：${e.message}`);
    }
  };

  const startRename = (idx, currentName) => {
    setRenamingIdx(idx);
    setRenameValue(currentName);
  };

  const handleRename = async (oldName) => {
    const newName = renameValue.trim();
    if (!newName || newName === oldName) {
      setRenamingIdx(-1);
      return;
    }
    try {
      const res = await savesApi.rename(oldName, newName);
      setMessage(res.message);
      setRenamingIdx(-1);
      loadSaves();
    } catch (e) {
      setMessage(`重命名失败：${e.message}`);
    }
  };

  return (
    <div className="fixed inset-0 z-30 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-[var(--bg-secondary)] border border-[var(--border-subtle)] rounded-xl shadow-2xl w-full max-w-md" onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-3 border-b border-[var(--border-subtle)]">
          <h2 className="font-serif text-gold-400 text-lg">💾 存档管理</h2>
          <button onClick={onClose} className="text-[var(--text-muted)] hover:text-[var(--text-primary)] text-lg">&times;</button>
        </div>

        <div className="p-5 space-y-4">
          {/* Create save */}
          <div className="space-y-1.5">
            <div className="flex gap-2">
              <input
                type="text"
                value={saveName}
                onChange={e => setSaveName(e.target.value)}
                onKeyDown={e => e.key === 'Enter' && handleSave()}
                placeholder="输入存档名称…"
                className="flex-1 px-3 py-2 bg-[var(--bg-panel)] border border-[var(--border-subtle)] rounded
                           text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)]
                           focus:outline-none focus:border-gold-600/50"
              />
              <button
                onClick={handleSave}
                className="px-4 py-2 bg-gold-700/40 border border-gold-600/40 text-gold-300 text-sm rounded
                           hover:bg-gold-700/60 transition-colors"
              >
                存档
              </button>
            </div>
            <p className="text-[10px] text-[var(--text-muted)] leading-relaxed px-1">
              {smartHint}
            </p>
          </div>

          {message && (
            <p className="text-xs text-emerald-400">{message}</p>
          )}

          {/* Save list */}
          <div className="max-h-64 overflow-y-auto space-y-1">
            {saves.length === 0 ? (
              <p className="text-sm text-[var(--text-muted)] text-center py-4">暂无存档</p>
            ) : (
              saves.map((s, idx) => (
                <div key={s.name} className="px-3 py-2 rounded hover:bg-[var(--bg-panel)] transition-colors">
                  {/* 名称行（普通 / 重命名中） */}
                  {renamingIdx === idx ? (
                    <div className="flex gap-1.5 mb-1.5">
                      <input
                        autoFocus
                        value={renameValue}
                        onChange={e => setRenameValue(e.target.value)}
                        onKeyDown={e => {
                          if (e.key === 'Enter') handleRename(s.name);
                          if (e.key === 'Escape') setRenamingIdx(-1);
                        }}
                        className="flex-1 px-2 py-1 bg-[var(--bg-panel)] border border-gold-600/40 rounded
                                   text-sm text-[var(--text-primary)] focus:outline-none focus:border-gold-600/60"
                      />
                      <button
                        onClick={() => handleRename(s.name)}
                        className="px-2 py-1 text-[10px] text-emerald-400 border border-emerald-600/30 rounded
                                   hover:bg-emerald-900/20 transition-colors"
                      >
                        确定
                      </button>
                      <button
                        onClick={() => setRenamingIdx(-1)}
                        className="px-2 py-1 text-[10px] text-[var(--text-muted)] hover:text-[var(--text-secondary)]"
                      >
                        取消
                      </button>
                    </div>
                  ) : (
                    <div className="flex items-center gap-1 mb-1">
                      <div className="flex-1 min-w-0">
                        <div className="text-sm text-[var(--text-primary)] truncate">{s.name}</div>
                        <div className="text-[10px] text-[var(--text-muted)]">
                          {s.size_kb} KB · {new Date(s.modified).toLocaleString('zh-CN')}
                        </div>
                      </div>
                    </div>
                  )}

                  {/* 操作按钮行 */}
                  {renamingIdx !== idx && (
                    <div className="flex gap-1.5">
                      <button
                        onClick={() => handleLoad(s.name)}
                        className="px-2 py-0.5 text-[10px] text-emerald-400 border border-emerald-600/30 rounded
                                   hover:bg-emerald-900/20 transition-colors"
                      >
                        读取
                      </button>
                      <button
                        onClick={() => handleOverwrite(s.name)}
                        className="px-2 py-0.5 text-[10px] text-sky-400 border border-sky-600/30 rounded
                                   hover:bg-sky-900/20 transition-colors"
                      >
                        覆盖
                      </button>
                      <button
                        onClick={() => startRename(idx, s.name)}
                        className="px-2 py-0.5 text-[10px] text-amber-400 border border-amber-600/30 rounded
                                   hover:bg-amber-900/20 transition-colors"
                      >
                        重命名
                      </button>
                      <button
                        onClick={() => handleDelete(s.name)}
                        className="px-2 py-0.5 text-[10px] text-vermillion-400 border border-vermillion-600/30 rounded
                                   hover:bg-vermillion-900/20 transition-colors"
                      >
                        删除
                      </button>
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
