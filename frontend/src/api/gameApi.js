/**
 * 游戏 API 客户端 — 所有后端调用集中在此
 */

const BASE = '/api';

// ── 邀请码管理 ──
let _inviteCode = sessionStorage.getItem('invite_code') || '';

export function setInviteCode(code) {
  _inviteCode = code;
  sessionStorage.setItem('invite_code', code);
}

export function getInviteCode() {
  return _inviteCode;
}

// ── 用户身份管理（昵称 → user_id） ──
let _userId = localStorage.getItem('dynasty_user_id') || '';

export function setUserId(id) {
  _userId = id;
  localStorage.setItem('dynasty_user_id', id);
}

export function getUserId() {
  return _userId;
}

export function clearIdentity() {
  _inviteCode = '';
  _userId = '';
  sessionStorage.removeItem('invite_code');
  localStorage.removeItem('dynasty_user_id');
}

function authHeaders() {
  const h = {};
  if (_inviteCode) h['X-Invite-Code'] = _inviteCode;
  // HTTP 头要求 ASCII，中文昵称需 URL 编码
  if (_userId) h['X-User-ID'] = encodeURIComponent(_userId);
  return h;
}


/**
 * Exponential backoff with jitter for retry/polling delays.
 * @param {number} attempt  0-based attempt index
 * @param {number} base     initial delay in ms (default 2000)
 * @param {number} cap      max delay in ms (default 15000)
 */
function backoffDelay(attempt, base = 2000, cap = 15000) {
  const delay = Math.min(base * Math.pow(2, attempt), cap);
  // Add 0-25% jitter to prevent thundering herd
  return delay + Math.random() * delay * 0.25;
}

async function request(path, options = {}) {
  const maxRetries = 2;
  let lastError;

  for (let attempt = 0; attempt <= maxRetries; attempt++) {
    try {
      const res = await fetch(`${BASE}${path}`, {
        headers: { 'Content-Type': 'application/json', ...authHeaders(), ...options.headers },
        ...options,
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        if (res.status === 401 && err.code === 'INVALID_INVITE_CODE') {
          clearIdentity();
          window.dispatchEvent(new Event('auth-required'));
        }
        if (res.status === 400 && err.code === 'MISSING_USER_ID') {
          window.dispatchEvent(new Event('auth-required'));
        }
        if (res.status >= 400 && res.status < 500) {
          throw new Error(err.detail || `HTTP ${res.status}`);
        }
        lastError = new Error(err.detail || `HTTP ${res.status}`);
      } else {
        return res.json();
      }
    } catch (e) {
      lastError = e;
      if (attempt < maxRetries && (e instanceof TypeError || e.message?.includes('50'))) {
        await new Promise(r => setTimeout(r, backoffDelay(attempt, 1000, 5000)));
        continue;
      }
    }
  }
  throw lastError;
}

/**
 * 通用 SSE 读取器
 *
 * @param {Response} res fetch 响应
 * @param {function} onStage 进度回调
 * @param {number} readTimeout 后续读取超时（毫秒），默认 30s
 * @param {number} firstTimeout 首次数据超时（毫秒），默认 5s
 *        — 用于快速检测代理缓冲（如 Vite dev proxy），
 *          正常 SSE 应在 3s 内发送心跳
 * @param {function} onNarrativeEvent 流式叙事事件回调（可选）
 *        签名: ({field, event}) => void
 */
async function readSSE(res, onStage, readTimeout = 30000, firstTimeout = 5000, onNarrativeEvent = null) {
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let result = null;
  let gotFirstData = false;

  try {
    while (true) {
      const timeout = gotFirstData ? readTimeout : firstTimeout;
      const readPromise = reader.read();
      const timeoutPromise = new Promise((_, reject) =>
        setTimeout(() => reject(new Error('SSE read timeout')), timeout)
      );

      let readResult;
      try {
        readResult = await Promise.race([readPromise, timeoutPromise]);
      } catch (timeoutErr) {
        console.warn(`SSE ${gotFirstData ? 'read' : 'first data'} timeout (${timeout}ms)`);
        reader.cancel().catch(() => {});
        break;
      }

      const { done, value } = readResult;
      if (done) break;
      gotFirstData = true;
      buffer += decoder.decode(value, { stream: true });

      const lines = buffer.split('\n');
      buffer = lines.pop() || '';

      let currentEvent = null;
      for (const line of lines) {
        if (line.startsWith('event: ')) {
          currentEvent = line.slice(7).trim();
        } else if (line.startsWith('data: ') && currentEvent) {
          try {
            const data = JSON.parse(line.slice(6));
            if (currentEvent === 'stage' && onStage) {
              onStage({ ...data, _isStage: true });
            } else if (currentEvent === 'heartbeat' && onStage) {
              onStage({ ...data, _isStage: false });
            } else if (currentEvent === 'narrative_event' && onNarrativeEvent) {
              onNarrativeEvent(data);
            } else if (currentEvent === 'turn_preview' && onNarrativeEvent) {
              // turn_preview 也通过 onNarrativeEvent 传递，标记类型以区分
              onNarrativeEvent({ ...data, _type: 'turn_preview' });
            } else if (currentEvent === 'complete') {
              result = data;
            } else if (currentEvent === 'error') {
              throw new Error(data.detail || '服务器处理失败');
            }
          } catch (parseErr) {
            if (parseErr.message && !parseErr.message.includes('JSON')) throw parseErr;
            console.warn('SSE JSON parse error:', parseErr);
          }
          currentEvent = null;
        } else if (line === '') {
          currentEvent = null;
        }
      }
    }
  } catch (e) {
    reader.cancel().catch(() => {});
    throw e;
  }

  return result;
}

// ── 认证 ──

export const authApi = {
  checkRequired: () => fetch(`${BASE}/auth/check`).then(r => r.json()),
  verify: (code) => fetch(`${BASE}/auth/verify`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code }),
  }).then(r => {
    if (!r.ok) throw new Error('邀请码无效');
    return r.json();
  }),
  login: (code, nickname) => fetch(`${BASE}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code, nickname }),
  }).then(async r => {
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `HTTP ${r.status}`);
    }
    return r.json();
  }),
};

// ── 游戏控制 ──

export const gameApi = {
  check:       ()           => request('/game/check'),
  newGame:     ()           => request('/game/new', { method: 'POST' }),
  submitAction:(input)      => request('/game/action', { method: 'POST', body: JSON.stringify({ input }) }),

  /**
   * SSE 流式创建新游戏
   *
   * 如果 SSE 连接建立成功（200 OK），说明服务器收到了请求并开始创建。
   * 抛出的错误会携带 serverStarted 标记，供 safeNewGame 判断。
   */
  newGameStream: async (onStage, onNarrativeEvent) => {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 180000);

    let serverStarted = false;

    try {
      const res = await fetch(`${BASE}/game/new/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        signal: controller.signal,
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }

      // 200 OK — 服务器收到请求，一定已经开始创建游戏
      serverStarted = true;

      const result = await readSSE(res, onStage, 30000, 5000, onNarrativeEvent);
      if (!result) throw new Error('未收到游戏创建结果');
      return result;
    } catch (e) {
      e.serverStarted = serverStarted;
      throw e;
    } finally {
      clearTimeout(timeoutId);
    }
  },

  /**
   * 安全创建新游戏 — SSE 优先，失败时智能恢复
   *
   * 核心逻辑：
   *   SSE 200 OK 已收到（serverStarted=true）→ 服务器一定在创建或已完成
   *     → 只轮询恢复，绝不 POST 创建第二个游戏
   *   SSE 根本没建立（网络错误等）→ 服务器没收到请求 → 用 POST 降级
   */
  safeNewGame: async (onStage, onNarrativeEvent) => {
    try {
      return await gameApi.newGameStream(onStage, onNarrativeEvent);
    } catch (sseError) {
      console.warn('New game SSE failed:', sseError.message, 'serverStarted:', sseError.serverStarted);

      if (sseError.serverStarted) {
        // ═══════════════════════════════════════
        // 服务器已开始创建 — 只轮询恢复，不创建重复游戏
        // ═══════════════════════════════════════
        if (onStage) onStage({ stage: 'recovery', message: '正在生成游戏世界…', _isStage: true });

        // 轮询最多 120 秒（API 可能需要 90s+）
        for (let i = 0; i < 20; i++) {
          await new Promise(r => setTimeout(r, backoffDelay(i)));
          try {
            const checkRes = await request('/game/check');
            if (checkRes.busy) continue;  // 仍在创建，继续等
            if (checkRes.has_game) {
              // 创建完成！获取状态和叙事
              const stateRes = await request('/game/state');
              if (stateRes.has_game) {
                // 尝试取回服务器缓存的 init_narrative
                let initNarrative = null;
                try {
                  const narRes = await request('/game/init-narrative');
                  initNarrative = narRes.init_narrative;
                } catch (_) { /* 取不到也不影响游戏 */ }
                console.info('Game recovered after SSE drop');
                return { state: stateRes.state, init_narrative: initNarrative, recovered: true };
              }
            }
            // 不 busy 且没有 game — 可能创建失败了，再等几轮确认
            if (i > 5) break;
          } catch (_) { /* 网络波动，继续轮询 */ }
        }
        // 轮询超时 — 不要创建重复游戏，让用户手动重试
        throw new Error('游戏创建超时，请刷新页面重试');
      }

      // ═══════════════════════════════════════
      // SSE 根本没建立（如网络断开）— 安全地用 POST 创建
      // ═══════════════════════════════════════
      if (onStage) onStage({ stage: 'retry', message: '正在生成游戏世界…', _isStage: true });
      const res = await fetch(`${BASE}/game/new`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }
      return await res.json();
    }
  },

  /**
   * SSE 流式提交选择
   */
  submitActionStream: async (input, onStage, expectedTurn, onNarrativeEvent) => {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 180000);

    let serverStarted = false;

    try {
      const res = await fetch(`${BASE}/game/action/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify({ input, expected_turn: expectedTurn }),
        signal: controller.signal,
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }

      serverStarted = true;

      const result = await readSSE(res, onStage, 30000, 5000, onNarrativeEvent);
      if (!result) throw new Error('未收到回合结果');
      return result;
    } catch (e) {
      e.serverStarted = serverStarted;
      throw e;
    } finally {
      clearTimeout(timeoutId);
    }
  },

  /**
   * 安全提交选择 — SSE 优先，断连后轮询恢复
   */
  safeSubmitAction: async (input, onStage, expectedTurn, onNarrativeEvent) => {
    try {
      return await gameApi.submitActionStream(input, onStage, expectedTurn, onNarrativeEvent);
    } catch (sseError) {
      console.warn('Action SSE failed:', sseError.message, 'serverStarted:', sseError.serverStarted);

      if (sseError.serverStarted) {
        // 服务器已开始处理 — 轮询等待完成（最多 180 秒）
        // ⚠ 关键：必须先等 busy=false 再检查 state！
        //   因为 advance_turn() 在回合执行最开始就把 current_turn+1 并 commit，
        //   但选项和叙事要等 API 返回后才保存。如果先检查 state 发现 current_turn 已推进，
        //   会误认为回合已完成，返回不完整的状态（无选项、无叙事）。
        if (onStage) onStage({ stage: 'recovery', message: '正在恢复连接…', _isStage: true });

        // 阶段1：等待 busy=false（服务器完成处理）
        let serverDone = false;
        for (let i = 0; i < 25; i++) {
          await new Promise(r => setTimeout(r, backoffDelay(i)));
          try {
            const checkRes = await request('/game/check');
            if (!checkRes.busy) {
              serverDone = true;
              break;
            }
            if (onStage) onStage({ stage: 'recovery', message: '服务器仍在处理中…', _isStage: true });
          } catch (_) { /* 网络波动，继续轮询 */ }
        }

        if (!serverDone) {
          throw new Error('回合处理超时，请刷新页面查看状态');
        }

        // 阶段2：服务器已完成，获取完整结果
        // 优先使用缓存的 turn_result（包含叙事+选项），比 /game/state 更完整
        try {
          const cachedResult = await request('/game/turn-result');
          if (cachedResult && cachedResult.turn_result && cachedResult.state) {
            console.info('Turn recovered with full result from cache');
            return { ...cachedResult, recovered: false };  // 有完整叙事，不标记为 recovered
          }
        } catch (_) { /* 缓存不可用，降级到 state */ }

        // 降级：从 state 恢复（无叙事）
        try {
          const stateRes = await request('/game/state');
          if (stateRes.has_game && stateRes.state?.meta?.current_turn > expectedTurn) {
            console.info(`Turn recovered from state: ${expectedTurn} → ${stateRes.state.meta.current_turn}`);
            return { state: stateRes.state, turn_result: null, recovered: true };
          }
        } catch (_) { /* ignore */ }

        throw new Error('回合恢复失败，请刷新页面');
      }

      // SSE 没建立 — 用 POST 降级（带 expected_turn 防重复）
      if (onStage) onStage({ stage: 'retry', message: '正在重试…', _isStage: true });
      return await request('/game/action', {
        method: 'POST',
        body: JSON.stringify({ input, expected_turn: expectedTurn }),
      });
    }
  },

  getState:    ()           => request('/game/state'),

  // 状态查询
  getProtagonist:  () => request('/game/protagonist'),
  getDynasty:      () => request('/game/dynasty'),
  getFamily:       () => request('/game/family'),
  getOptions:      () => request('/game/options'),
  getNpcs:         () => request('/game/npcs'),
  getTree:         () => request('/game/tree'),
  getHistory:      () => request('/game/history'),
  getDynastyEvents:() => request('/game/dynasty-events'),
  getRelationships:() => request('/game/relationships'),
  getCost:         () => request('/game/cost'),
  getInitNarrative:() => request('/game/init-narrative').then(r => r.init_narrative || null),
  getTurnResult:   () => request('/game/turn-result'),

  // 叙事历史持久化（Issue 11 + Gate 2.5 代际校验）
  saveNarrativeHistory: (history, epoch) => request('/game/narrative-history', {
    method: 'POST',
    body: JSON.stringify(epoch == null ? { history } : { history, epoch }),
  }),
  loadNarrativeHistory: () => request('/game/narrative-history')
    .then(r => ({ history: r.history || [], epoch: r.epoch ?? 0 })),

  // 继承人 / 传承
  getHeirCandidates: () => request('/game/heir/candidates'),
  designateHeir: (childId) => request('/game/heir', { method: 'POST', body: JSON.stringify({ child_id: childId }) }),
  revokeHeir:    ()        => request('/game/heir/revoke', { method: 'POST' }),
  executeSuccession: (heirChildId, cause) => request('/game/succession', {
    method: 'POST', body: JSON.stringify({ heir_child_id: heirChildId, cause }),
  }),
};

// ── 存档 ──

export const savesApi = {
  list:   ()     => request('/saves'),
  create: (name) => request('/saves', { method: 'POST', body: JSON.stringify({ name }) }),
  load:   (name) => request(`/saves/${encodeURIComponent(name)}/load`, { method: 'POST' }),
  remove: (name) => request(`/saves/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  rename: (name, newName) => request(`/saves/${encodeURIComponent(name)}/rename`, { method: 'POST', body: JSON.stringify({ new_name: newName }) }),
};

// ── 调试 ──

export const debugApi = {
  advanceTurns: (count = 5, autoChoice = 'A') =>
    request('/debug/advance-turns', { method: 'POST', body: JSON.stringify({ count, auto_choice: autoChoice }) }),
  setStat: (target, field, value) =>
    request('/debug/set-stat', { method: 'POST', body: JSON.stringify({ target, field, value }) }),
  triggerEvent: (eventType) =>
    request('/debug/trigger-event', { method: 'POST', body: JSON.stringify({ event_type: eventType }) }),
  dbDump: () => request('/debug/db-dump'),
};


// ═══════════════════════════════════════════
// 前端版本自动检测 — 解决手机端无法强制刷新的问题
// ═══════════════════════════════════════════
//
// 工作原理：
//   1. 页面加载时获取后端 /api/version（基于 dist/ 文件名 hash）
//   2. 存入 sessionStorage
//   3. 每次提交回合前再次检查版本
//   4. 若版本不同 → 说明服务端已部署新前端 → 自动 reload
//
// 这样即使手机浏览器缓存了旧 index.html，也能在下次操作时自动更新。

let _knownVersion = null;

async function fetchVersion() {
  try {
    const res = await fetch(`${BASE}/version`);
    if (!res.ok) return null;
    const data = await res.json();
    return data.version || null;
  } catch {
    return null;
  }
}

/**
 * 初始化版本检测 — 在 App 启动时调用一次
 */
export async function initVersionCheck() {
  const ver = await fetchVersion();
  if (ver && ver !== 'dev') {
    _knownVersion = ver;
    sessionStorage.setItem('dynasty_frontend_version', ver);
  }
}

/**
 * 检查前端版本是否过期 — 在关键操作前调用
 * 如果检测到版本不匹配，自动刷新页面。
 * @returns {boolean} true 如果版本一致（或无法检测），false 如果触发了刷新
 */
export async function checkVersionBeforeAction() {
  if (!_knownVersion) {
    // 首次未初始化，尝试初始化
    _knownVersion = sessionStorage.getItem('dynasty_frontend_version');
    if (!_knownVersion) return true; // 无基准版本，跳过检查
  }

  const currentVer = await fetchVersion();
  if (!currentVer || currentVer === 'dev') return true;

  if (currentVer !== _knownVersion) {
    console.warn(
      `[版本检测] 前端版本已更新: ${_knownVersion} → ${currentVer}，即将刷新页面`
    );
    // 清除缓存标记，更新版本号
    sessionStorage.setItem('dynasty_frontend_version', currentVer);
    // 强制刷新（true = 绕过缓存）
    window.location.reload();
    return false;
  }
  return true;
}
