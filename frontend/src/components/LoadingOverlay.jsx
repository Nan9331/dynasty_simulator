/**
 * 加载指示器
 * 
 * fullscreen=true: 全屏遮罩（用于新游戏创建、存档加载等无内容可展示的场景）
 * fullscreen=false: 底部浮动条（用于回合处理中，不阻塞用户浏览）
 */
export default function LoadingOverlay({ message, fullscreen = true }) {
  if (fullscreen) {
    return (
      <div className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm flex flex-col items-center justify-center gap-4">
        <div className="relative">
          <div className="loading-ripple" />
          <div className="loading-ripple" style={{ animationDelay: '0.4s' }} />
          <div className="loading-ripple" style={{ animationDelay: '0.8s' }} />
        </div>
        <p className="text-gold-400 font-serif text-lg mt-4">{message || '请稍候…'}</p>
      </div>
    );
  }

  // 非阻塞：底部浮动条
  return (
    <div className="fixed bottom-4 left-1/2 -translate-x-1/2 z-30
      bg-[var(--bg-card)]/95 border border-gold-600/30 rounded-full
      px-5 py-2.5 flex items-center gap-3 shadow-lg shadow-black/40
      backdrop-blur-sm panel-enter">
      <div className="relative flex items-center justify-center w-5 h-5">
        <div className="loading-ripple" style={{ width: 8, height: 8 }} />
        <div className="loading-ripple" style={{ width: 8, height: 8, animationDelay: '0.4s', position: 'absolute' }} />
      </div>
      <span className="text-gold-400/90 font-serif text-sm whitespace-nowrap">
        {message || '笔墨正在挥毫…'}
      </span>
    </div>
  );
}
