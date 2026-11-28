import { useState, useEffect } from 'react';

export default function ErrorBanner({ message, onDismiss }) {
  useEffect(() => {
    const t = setTimeout(onDismiss, 8000);
    return () => clearTimeout(t);
  }, [message, onDismiss]);

  return (
    <div className="fixed top-0 left-0 right-0 z-50 flex justify-center p-3 pointer-events-none">
      <div className="bg-vermillion-900/90 border border-vermillion-600 text-vermillion-100 px-5 py-3 rounded-lg shadow-xl pointer-events-auto flex items-center gap-3 max-w-xl backdrop-blur">
        <span className="text-lg">⚠</span>
        <span className="text-sm flex-1">{message}</span>
        <button onClick={onDismiss} className="text-vermillion-300 hover:text-white text-lg leading-none">&times;</button>
      </div>
    </div>
  );
}
