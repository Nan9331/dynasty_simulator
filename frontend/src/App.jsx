import { useState, useEffect } from 'react';
import useGameState from './hooks/useGameState';
import AuthGate from './components/AuthGate';
import StartScreen from './components/StartScreen';
import GameScreen from './components/GameScreen';
import ErrorBanner from './components/ErrorBanner';
import LoadingOverlay from './components/LoadingOverlay';
import { initVersionCheck } from './api/gameApi';

export default function App() {
  return (
    <AuthGate>
      <GameApp />
    </AuthGate>
  );
}

function GameApp() {
  const game = useGameState();
  const [screen, setScreen] = useState('loading'); // 'loading' | 'start' | 'game'

  useEffect(() => {
    (async () => {
      // 初始化前端版本检测（手机端自动刷新机制）
      initVersionCheck();
      const has = await game.checkGame();
      setScreen(has ? 'start' : 'start'); // always show start, but with continue option
    })();
  }, []);

  const handleNewGame = async () => {
    // 立即切换到游戏画面，让 NarrativePanel 可以渲染流式叙事事件
    // （不等 newGame() 完成，否则流式事件到达时 GameScreen 还没挂载）
    setScreen('game');
    try {
      await game.newGame();
    } catch (e) {
      // 创建失败时退回开始界面
      setScreen('start');
    }
  };

  const handleContinue = async () => {
    await game.continueGame();
    setScreen('game');
  };

  const handleLoadSave = async (name) => {
    await game.loadSave(name);
    setScreen('game');
  };

  return (
    <div className="min-h-screen bg-[var(--bg-primary)] text-[var(--text-primary)]">
      {game.error && <ErrorBanner message={game.error} onDismiss={game.clearError} />}
      {/* 全屏遮罩仅在非游戏画面（无内容可浏览时）显示 */}
      {game.loading && screen !== 'game' && <LoadingOverlay message={game.loadingMsg} fullscreen={true} />}
      {/* 游戏中的加载使用非阻塞浮动条 */}
      {game.loading && screen === 'game' && <LoadingOverlay message={game.loadingMsg} fullscreen={false} />}

      {screen === 'loading' && (
        <div className="flex items-center justify-center min-h-screen">
          <div className="loading-ripple" />
        </div>
      )}

      {screen === 'start' && (
        <StartScreen
          hasGame={game.hasGame}
          onNewGame={handleNewGame}
          onContinue={handleContinue}
          onLoadSave={handleLoadSave}
          loading={game.loading}
        />
      )}

      {screen === 'game' && (
        <GameScreen game={game} onExit={() => setScreen('start')} />
      )}
    </div>
  );
}
