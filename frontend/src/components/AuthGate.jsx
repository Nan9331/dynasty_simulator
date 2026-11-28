import { useState, useEffect } from 'react';
import {
  authApi, setInviteCode, getInviteCode,
  setUserId, getUserId, clearIdentity,
} from '../api/gameApi';

/**
 * 认证门 — 邀请码 + 昵称两步验证
 * 
 * 流程：
 *   1. 检查 localStorage 是否有缓存的身份
 *   2. 有 → 尝试自动登录 → 成功则直接进入
 *   3. 无 → 显示邀请码输入 → 通过后显示昵称输入 → 完成
 * 
 * 身份恢复：
 *   localStorage 被清除后，用户重新输入同一昵称即可找回数据
 */
export default function AuthGate({ children }) {
  // 'checking' | 'invite' | 'nickname' | 'verified'
  const [step, setStep] = useState('checking');
  const [code, setCode] = useState('');
  const [nickname, setNickname] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [welcomeBack, setWelcomeBack] = useState(false);

  useEffect(() => {
    checkAuth();
    const handler = () => {
      clearIdentity();
      setStep('invite');
      setCode('');
      setNickname('');
    };
    window.addEventListener('auth-required', handler);
    return () => window.removeEventListener('auth-required', handler);
  }, []);

  async function checkAuth() {
    try {
      const { required } = await authApi.checkRequired();
      if (!required) {
        // 开发模式 — 不需要邀请码
        if (!getUserId()) setUserId('default');
        setStep('verified');
        return;
      }

      // 尝试用缓存身份自动登录
      const cachedCode = getInviteCode();
      const cachedUser = getUserId();
      if (cachedCode && cachedUser) {
        try {
          const res = await authApi.login(cachedCode, cachedUser);
          setInviteCode(cachedCode);
          setUserId(res.user_id);
          setStep('verified');
          return;
        } catch {
          // 缓存失效，走正常流程
          clearIdentity();
        }
      }
      setStep('invite');
    } catch {
      // 后端不可达 → 先放行
      setStep('verified');
    }
  }

  async function handleInviteSubmit(e) {
    e.preventDefault();
    if (!code.trim()) return;
    setLoading(true);
    setError('');
    try {
      await authApi.verify(code.trim());
      setInviteCode(code.trim());
      // 如果 localStorage 中有旧昵称，预填
      const cached = getUserId();
      if (cached && cached !== 'default') setNickname(cached);
      setStep('nickname');
    } catch {
      setError('邀请码无效，请重新输入');
    } finally {
      setLoading(false);
    }
  }

  async function handleNicknameSubmit(e) {
    e.preventDefault();
    const name = nickname.trim();
    if (!name) return;
    if (name.length < 2 || name.length > 8) {
      setError('昵称需要 2-8 个字符');
      return;
    }
    setLoading(true);
    setError('');
    try {
      const res = await authApi.login(getInviteCode(), name);
      setUserId(res.user_id);
      if (res.has_existing_data) {
        setWelcomeBack(true);
      }
      setStep('verified');
    } catch (err) {
      setError(err.message || '登录失败');
    } finally {
      setLoading(false);
    }
  }

  // ── 渲染 ──

  if (step === 'checking') {
    return (
      <div className="min-h-screen bg-[var(--bg-primary)] flex items-center justify-center">
        <div className="loading-ripple" />
      </div>
    );
  }

  if (step === 'verified') return children;

  return (
    <div className="min-h-screen bg-[var(--bg-primary)] flex items-center justify-center px-4">
      <div className="w-full max-w-sm">
        {/* 标题 */}
        <div className="text-center mb-8">
          <div className="text-3xl mb-2">🏯</div>
          <h1 className="font-serif text-xl text-gold-400 tracking-widest">
            架空古代家族模拟器
          </h1>
          <p className="text-xs text-[var(--text-muted)] mt-2 tracking-wide">
            女尊男卑 · 世代经营
          </p>
        </div>

        <div className="bg-[var(--bg-card)]/60 border border-[var(--border-subtle)] rounded-lg p-6">
          {step === 'invite' ? (
            <>
              <p className="text-sm text-[var(--text-secondary)] text-center mb-4 font-serif">
                本游戏处于内测阶段，请输入邀请码
              </p>
              <div>
                <input
                  type="text"
                  value={code}
                  onChange={e => { setCode(e.target.value); setError(''); }}
                  onKeyDown={e => e.key === 'Enter' && handleInviteSubmit(e)}
                  placeholder="请输入邀请码"
                  autoFocus
                  className="w-full px-3 py-2.5 bg-[var(--bg-panel)] border border-[var(--border-subtle)]
                    rounded text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)]/50
                    focus:outline-none focus:border-gold-500/50 transition-colors text-center tracking-widest"
                />
                {error && (
                  <p className="text-xs text-vermillion-400 text-center mt-2">{error}</p>
                )}
                <button
                  onClick={handleInviteSubmit}
                  disabled={loading || !code.trim()}
                  className="w-full mt-3 py-2.5 bg-gold-600/20 border border-gold-500/30 rounded
                    text-sm text-gold-400 font-medium tracking-wide
                    hover:bg-gold-600/30 hover:border-gold-500/50 transition-all
                    disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  {loading ? '验证中…' : '下一步'}
                </button>
              </div>
            </>
          ) : (
            <>
              <p className="text-sm text-[var(--text-secondary)] text-center mb-1 font-serif">
                请输入您的昵称
              </p>
              <p className="text-xs text-[var(--text-muted)] text-center mb-4">
                换设备后输入相同昵称可找回存档
              </p>
              <div>
                <input
                  type="text"
                  value={nickname}
                  onChange={e => { setNickname(e.target.value); setError(''); }}
                  onKeyDown={e => e.key === 'Enter' && handleNicknameSubmit(e)}
                  placeholder="2-8个字符"
                  autoFocus
                  maxLength={8}
                  className="w-full px-3 py-2.5 bg-[var(--bg-panel)] border border-[var(--border-subtle)]
                    rounded text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)]/50
                    focus:outline-none focus:border-gold-500/50 transition-colors text-center tracking-widest"
                />
                {error && (
                  <p className="text-xs text-vermillion-400 text-center mt-2">{error}</p>
                )}
                <button
                  onClick={handleNicknameSubmit}
                  disabled={loading || nickname.trim().length < 2}
                  className="w-full mt-3 py-2.5 bg-gold-600/20 border border-gold-500/30 rounded
                    text-sm text-gold-400 font-medium tracking-wide
                    hover:bg-gold-600/30 hover:border-gold-500/50 transition-all
                    disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  {loading ? '登录中…' : '进入游戏'}
                </button>
                <button
                  onClick={() => { setStep('invite'); setError(''); }}
                  className="w-full mt-2 py-1.5 text-xs text-[var(--text-muted)]
                    hover:text-[var(--text-secondary)] transition-colors"
                >
                  ← 返回修改邀请码
                </button>
              </div>
            </>
          )}
        </div>

        <p className="text-[10px] text-[var(--text-muted)]/40 text-center mt-6">
          内测版本 · 数据可能随时重置
        </p>
      </div>
    </div>
  );
}
