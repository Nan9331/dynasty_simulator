import { useState } from 'react';
import TopBar from './TopBar';
import NarrativePanel from './NarrativePanel';
import OptionsPanel from './OptionsPanel';
import StatusPanel from './StatusPanel';
import SaveDialog from './SaveDialog';
import SuccessionDialog from './SuccessionDialog';

export default function GameScreen({ game, onExit }) {
  const { gameState, loading, narrativeHistory, successionData, streamingEvents } = game;
  const [showSave, setShowSave] = useState(false);
  const [mobileTab, setMobileTab] = useState('narrative');
  const [optionsCollapsed, setOptionsCollapsed] = useState(true);

  const meta = gameState?.meta;
  const protagonist = gameState?.protagonist;
  const options = gameState?.options;
  const hasOptions = options?.options?.length > 0;

  return (
    <div className="h-screen flex flex-col overflow-hidden">
      <TopBar
        meta={meta}
        protagonist={protagonist}
        onSave={() => setShowSave(true)}
        onExit={onExit}
      />

      {/* Mobile Tab Bar */}
      <div className="md:hidden flex border-b border-[var(--border-subtle)] bg-[var(--bg-secondary)]">
        {[
          ['narrative', '📜 叙事'],
          ['status', '👤 状态'],
          ['action', '🎯 行动'],
        ].map(([key, label]) => (
          <button
            key={key}
            onClick={() => setMobileTab(key)}
            className={`flex-1 py-2.5 text-sm font-medium transition-colors relative
              ${mobileTab === key
                ? 'text-gold-400 border-b-2 border-gold-400'
                : 'text-[var(--text-muted)] hover:text-[var(--text-secondary)]'
              }`}
          >
            {label}
            {key === 'action' && hasOptions && mobileTab !== 'action' && (
              <span className="absolute top-1.5 right-1/4 w-1.5 h-1.5 bg-gold-400 rounded-full" />
            )}
          </button>
        ))}
      </div>

      <div className="flex-1 flex overflow-hidden">

        {/* ══ Desktop Layout ══ */}
        <div className="hidden md:flex flex-1 flex-col overflow-hidden">
          <div className="flex-1 overflow-y-auto min-h-0">
            <NarrativePanel
              narrativeHistory={narrativeHistory}
              turnResult={game.turnResult}
              loading={loading}
              dynastyData={gameState?.dynasty}
              familyData={gameState?.family}
              streamingEvents={streamingEvents}
            />
          </div>
          <div className="shrink-0">
            {hasOptions && (
              <button
                onClick={() => setOptionsCollapsed(!optionsCollapsed)}
                className="w-full flex items-center justify-center gap-1.5 py-1 
                  border-t border-[var(--border-subtle)] bg-[var(--bg-secondary)]
                  text-[10px] text-[var(--text-muted)] hover:text-gold-400 transition-colors"
              >
                <span>{optionsCollapsed ? '▼' : '▲'}</span>
                <span>{optionsCollapsed ? '展开选项面板' : '收起选项面板'}</span>
                <span>{optionsCollapsed ? '▼' : '▲'}</span>
              </button>
            )}
            {!optionsCollapsed && (
              <OptionsPanel options={options} onSubmit={game.submitAction} loading={loading} />
            )}
          </div>
        </div>

        <div className="hidden md:block w-[420px] lg:w-[480px] border-l border-[var(--border-subtle)]
          overflow-y-auto bg-[var(--bg-secondary)]/50">
          <StatusPanel gameState={gameState} />
        </div>

        {/* ══ Mobile: 叙事 Tab — 叙事 + 底部可展开选项 ══ */}
        {/* ══ Mobile: 叙事 Tab — 始终挂载，CSS 隐藏（保留动画状态 + 滚动位置） ══ */}
        <div className={`md:hidden flex-1 flex flex-col overflow-hidden ${mobileTab !== 'narrative' ? 'hidden' : ''}`}>
            {/* 叙事内容：展开选项时压缩，收起时占满 */}
            <div className={`overflow-y-auto min-h-0 ${!optionsCollapsed ? 'max-h-[30vh] shrink-0' : 'flex-1'}`}>
              <NarrativePanel
                narrativeHistory={narrativeHistory}
                turnResult={game.turnResult}
                loading={loading}
                dynastyData={gameState?.dynasty}
                familyData={gameState?.family}
                streamingEvents={streamingEvents}
              />
            </div>
            {/* 展开/收起按钮 */}
            {hasOptions && (
              <button
                onClick={() => setOptionsCollapsed(!optionsCollapsed)}
                className="shrink-0 w-full flex items-center justify-center gap-1.5 py-2
                  border-t border-[var(--border-subtle)] bg-[var(--bg-secondary)]
                  text-[10px] text-gold-400/80 hover:text-gold-400 transition-colors"
              >
                <span>{optionsCollapsed ? '▼' : '▲'}</span>
                <span>{optionsCollapsed ? '展开选项面板' : '收起选项面板'}</span>
                <span>{optionsCollapsed ? '▼' : '▲'}</span>
              </button>
            )}
            {/* 选项面板：展开时占满剩余空间，内部只有选项列表滚动 */}
            {!optionsCollapsed && (
              <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
                <OptionsPanel options={options} onSubmit={game.submitAction} loading={loading} fullscreen />
              </div>
            )}
        </div>

        {/* ══ Mobile: 状态 Tab — 始终挂载，CSS 隐藏 ══ */}
        <div className={`md:hidden flex-1 overflow-y-auto bg-[var(--bg-secondary)]/50 ${mobileTab !== 'status' ? 'hidden' : ''}`}>
            <StatusPanel gameState={gameState} />
        </div>

        {/* ══ Mobile: 行动 Tab — 始终挂载，CSS 隐藏 ══ */}
        <div className={`md:hidden flex-1 flex flex-col overflow-hidden bg-[var(--bg-secondary)] ${mobileTab !== 'action' ? 'hidden' : ''}`}>
            <OptionsPanel
              options={options}
              onSubmit={(...args) => {
                game.submitAction(...args);
                setMobileTab('narrative');
                setOptionsCollapsed(true);
              }}
              loading={loading}
              fullscreen
            />
        </div>
      </div>

      {showSave && (
        <SaveDialog onSave={game.saveGame} onLoad={game.loadSave} onClose={() => setShowSave(false)} gameState={gameState} />
      )}
      {successionData && (
        <SuccessionDialog
          cause={successionData.cause}
          onExecute={game.executeSuccession}
          onDismiss={() => game.setSuccessionData(null)}
        />
      )}
    </div>
  );
}
