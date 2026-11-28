import { useState, useCallback, useRef } from 'react';
import { gameApi, savesApi, checkVersionBeforeAction } from '../api/gameApi';

/**
 * 游戏状态管理 Hook
 * 
 * 集中管理：游戏状态、回合结果、加载状态、错误
 * 
 * Issue 9:  传递 optionTitles 到 narrativeHistory
 * Issue 11: 叙事历史持久化到服务器
 */
export default function useGameState() {
  const [gameState, setGameState] = useState(null);
  const [turnResult, setTurnResult] = useState(null);
  const [initNarrative, setInitNarrative] = useState(null);
  const [hasGame, setHasGame] = useState(false);

  const [loading, setLoading] = useState(false);
  const [loadingMsg, setLoadingMsg] = useState('');
  const [error, setError] = useState(null);
  const [successionData, setSuccessionData] = useState(null);

  const [narrativeHistory, setNarrativeHistory] = useState([]);
  // Gate 2.5: 当前叙事历史代际（读档/新游戏会递增），保存历史时需带回
  const narrativeEpochRef = useRef(0);
  // 流式叙事事件（API 生成过程中实时推送的预览事件）
  const [streamingEvents, setStreamingEvents] = useState(null);

  const clearError = useCallback(() => setError(null), []);

  // ── 叙事历史持久化（Gate 2.5：带代际号，过期写入被服务端拒绝）──
  const persistNarrativeHistory = useCallback(async (history, epoch = null) => {
    try {
      const writeEpoch = epoch == null ? narrativeEpochRef.current : epoch;
      const res = await gameApi.saveNarrativeHistory(history, writeEpoch);
      if (res && res.stale) {
        console.warn('[叙事历史] 写入被拒：该历史属于读档/新游戏前的旧页面（epoch 过期）');
      }
      return res;
    } catch (e) {
      console.warn('Failed to persist narrative history:', e);
    }
  }, []);

  // ── 检查是否有存档 ──
  const checkGame = useCallback(async () => {
    try {
      const res = await gameApi.check();
      setHasGame(res.has_game);
      if (res.has_game) {
        const stateRes = await gameApi.getState();
        if (stateRes.has_game) {
          setGameState(stateRes.state);
        }
      }
      return res.has_game;
    } catch (e) {
      setError(e.message);
      return false;
    }
  }, []);

  // ── 新游戏 ──
  const newGame = useCallback(async () => {
    setLoading(true);
    setLoadingMsg('正在生成游戏世界…');
    setError(null);
    setTurnResult(null);
    setInitNarrative(null);
    setGameState(null);       // ← 清空旧游戏状态，防止 GameScreen 显示上局数据
    setNarrativeHistory([]);
    setSuccessionData(null);
    setStreamingEvents(null);
    try {
      // 流式叙事事件回调（init 也支持流式了）
      const onNarrativeEvent = (data) => {
        if (data.field === 'national_events' || data.field === 'family_events') {
          setStreamingEvents(prev => {
            const updated = prev || { national_events: [], family_events: [] };
            return { ...updated, [data.field]: [...(updated[data.field] || []), data.event] };
          });
          setLoadingMsg('世界初始化中…');
        }
      };

      const res = await gameApi.safeNewGame((stageData) => {
        if (stageData._isStage !== false) {
          setLoadingMsg(stageData.message || '正在生成游戏世界…');
        }
      }, onNarrativeEvent);
      setStreamingEvents(null);  // 清除流式预览
      setGameState(res.state);
      setInitNarrative(res.init_narrative);
      setHasGame(true);
      narrativeEpochRef.current = res.narrative_epoch ?? 0;
      const history = [{ type: 'init', data: res.init_narrative, meta: res.state.meta,
        dynastySnapshot: res.state.dynasty || null, familySnapshot: res.state.family || null }];
      setNarrativeHistory(history);
      persistNarrativeHistory(history);
      return res;
    } catch (e) {
      setError(e.message);
      throw e;
    } finally {
      setLoading(false);
      setLoadingMsg('');
    }
  }, [persistNarrativeHistory]);

  // ── 提交选择 ──
  // Issue 9: onSubmit now accepts (input, optionTitles)
  // Issue 8 (R4): also pass optionsFull for displaying full option text
  // R10: SSE流式提交，带进度回调
  // Fix: 使用 safeSubmitAction 防止 SSE 断连导致重复执行
  const submitAction = useCallback(async (input, optionTitles, optionsFull, optionsContext) => {
    setLoading(true);
    setLoadingMsg('正在处理回合…');
    setError(null);
    setStreamingEvents(null);  // 重置流式事件
    try {
      // 检查前端版本是否过期（手机端自动刷新）
      const versionOk = await checkVersionBeforeAction();
      if (!versionOk) return; // 已触发刷新，不继续

      // 记录提交前的回合数，用于防重复执行
      const expectedTurn = gameState?.meta?.current_turn || 0;
      // Gate 2.5: 捕获回合开始时的叙事代际，回合完成时若已换档则丢弃结果
      const turnEpoch = narrativeEpochRef.current;

      // 流式叙事事件回调
      const onNarrativeEvent = (data) => {
        if (data._type === 'turn_preview') {
          // 机械数据预览（选择、属性、季度结算）— API 调用前就绑定
          setStreamingEvents(prev => ({
            ...(prev || { national_events: [], family_events: [] }),
            turnPreview: data,
          }));
          setLoadingMsg('叙事生成中…');
        } else if (data.field === 'national_events' || data.field === 'family_events') {
          setStreamingEvents(prev => {
            const updated = prev || { national_events: [], family_events: [] };
            return { ...updated, [data.field]: [...(updated[data.field] || []), data.event] };
          });
          setLoadingMsg('叙事生成中…');
        }
      };

      const res = await gameApi.safeSubmitAction(input, (stageData) => {
        // 只在阶段事件时更新提示，心跳不覆盖（保留"正在生成叙事…"等有意义的信息）
        if (stageData._isStage !== false) {
          setLoadingMsg(stageData.message || '处理中…');
        }
      }, expectedTurn, onNarrativeEvent);

      // Gate 2.5: 回合期间若发生读档/新游戏，本回合结果属于旧代际，直接丢弃
      if (narrativeEpochRef.current !== turnEpoch) {
        console.warn('[叙事历史] 丢弃过期回合：游戏已换档（读档/新游戏）');
        return res;
      }

      // complete 到达，清除流式预览
      setStreamingEvents(null);
      setGameState(res.state);

      if (res.recovered) {
        // SSE 断连后恢复 — 叙事丢失，添加恢复提示
        const recoveryEntry = {
          type: 'recovered',
          meta: res.state.meta,
          input,
          optionTitles: optionTitles || {},
          optionsFull: optionsFull || null,
          optionsContext: optionsContext || '',
          dynastySnapshot: res.state.dynasty || null,
          familySnapshot: res.state.family || null,
        };
        setNarrativeHistory(prev => {
          const updated = [...prev, recoveryEntry];
          persistNarrativeHistory(updated);
          return updated;
        });
      } else {
        setTurnResult(res.turn_result);
        const newEntry = {
          type: 'turn',
          data: res.turn_result,
          meta: res.state.meta,
          input,
          optionTitles: optionTitles || {},
          optionsFull: optionsFull || null,  // #8: full option data for display
          optionsContext: optionsContext || '',  // #10: 选项引导语，叙事回看时显示
          // R12: 快照当前王朝/家族数据，避免历史回合内容丢失
          dynastySnapshot: res.state.dynasty || null,
          familySnapshot: res.state.family || null,
        };
        setNarrativeHistory(prev => {
          const updated = [...prev, newEntry];
          persistNarrativeHistory(updated);
          return updated;
        });
        if (res.succession_trigger === 'death') {
          setSuccessionData({ cause: 'death' });
        }
      }
      return res;
    } catch (e) {
      setError(e.message);
      throw e;
    } finally {
      setLoading(false);
      setLoadingMsg('');
    }
  }, [gameState, persistNarrativeHistory]);

  // ── 继续游戏（加载已有存档）──
  const continueGame = useCallback(async () => {
    setLoading(true);
    setLoadingMsg('正在加载…');
    try {
      const stateRes = await gameApi.getState();
      if (stateRes.has_game) {
        setGameState(stateRes.state);
        setHasGame(true);
        // Issue 11: 尝试从服务器恢复叙事历史（Gate 2.5: 同时取回代际号）
        let restoredHistory = null;
        try {
          const histRes = await gameApi.loadNarrativeHistory();
          restoredHistory = histRes.history;
          if (typeof histRes.epoch === 'number') narrativeEpochRef.current = histRes.epoch;
        } catch (e) {
          console.warn('No narrative history to restore:', e);
        }
        if (restoredHistory && restoredHistory.length > 0) {
          setNarrativeHistory(restoredHistory);
        } else {
          // 叙事历史为空（可能 SSE 中断导致未持久化）
          // 尝试从服务器获取 init-narrative 作为回退
          let fallbackHistory = [{ type: 'resume', meta: stateRes.state.meta }];
          try {
            const initNar = await gameApi.getInitNarrative();
            if (initNar && (initNar.national_events?.length > 0 || initNar.family_events?.length > 0)) {
              fallbackHistory = [{ type: 'init', data: initNar, meta: stateRes.state.meta,
                dynastySnapshot: stateRes.state.dynasty || null, familySnapshot: stateRes.state.family || null }];
              setInitNarrative(initNar);
            }
          } catch (e) {
            console.warn('No init narrative to restore:', e);
          }
          setNarrativeHistory(fallbackHistory);
          persistNarrativeHistory(fallbackHistory);
        }
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
      setLoadingMsg('');
    }
  }, [persistNarrativeHistory]);

  // ── 存档操作 ──
  const saveGame = useCallback(async (name) => {
    try {
      // 先确保叙事历史已持久化
      await persistNarrativeHistory(narrativeHistory);
      return await savesApi.create(name);
    } catch (e) {
      setError(e.message);
      throw e;
    }
  }, [narrativeHistory, persistNarrativeHistory]);

  const loadSave = useCallback(async (name) => {
    setLoading(true);
    setLoadingMsg('正在读取存档…');
    try {
      const res = await savesApi.load(name);
      setGameState(res.state);
      setHasGame(true);
      setTurnResult(null);
      // Gate 2.5: 读档推进了服务端代际，记录新代际号
      narrativeEpochRef.current = res.narrative_epoch ?? 0;
      // Issue 11: 尝试恢复该存档的叙事历史
      let restoredHistory = null;
      try {
        const histRes = await gameApi.loadNarrativeHistory();
        restoredHistory = histRes.history;
        if (typeof histRes.epoch === 'number') narrativeEpochRef.current = histRes.epoch;
      } catch (e) {
        console.warn('No narrative history in save:', e);
      }
      if (restoredHistory && restoredHistory.length > 0) {
        setNarrativeHistory(restoredHistory);
      } else {
        // 无历史时，构建一个含上回提要的 resume 条目
        setNarrativeHistory([{
          type: 'resume',
          meta: res.state.meta,
          lastNarrative: null, // 无叙事可恢复
        }]);
      }
      return res;
    } catch (e) {
      setError(e.message);
      throw e;
    } finally {
      setLoading(false);
      setLoadingMsg('');
    }
  }, []);

  // ── 传承 ──
  const executeSuccession = useCallback(async (heirChildId, cause) => {
    setLoading(true);
    setLoadingMsg('正在执行代际传承…');
    try {
      const res = await gameApi.executeSuccession(heirChildId, cause);
      setGameState(res.state);
      setSuccessionData(null);
      const newEntry = {
        type: 'succession',
        data: res,
        meta: res.state.meta,
      };
      setNarrativeHistory(prev => {
        const updated = [...prev, newEntry];
        persistNarrativeHistory(updated);
        return updated;
      });
      return res;
    } catch (e) {
      setError(e.message);
      throw e;
    } finally {
      setLoading(false);
      setLoadingMsg('');
    }
  }, [persistNarrativeHistory]);

  // ── 刷新状态 ──
  const refreshState = useCallback(async () => {
    try {
      const stateRes = await gameApi.getState();
      if (stateRes.has_game) {
        setGameState(stateRes.state);
      }
    } catch (e) {
      setError(e.message);
    }
  }, []);

  return {
    gameState,
    turnResult,
    initNarrative,
    hasGame,
    loading,
    loadingMsg,
    error,
    successionData,
    narrativeHistory,
    streamingEvents,
    checkGame,
    newGame,
    submitAction,
    continueGame,
    saveGame,
    loadSave,
    executeSuccession,
    refreshState,
    clearError,
    setSuccessionData,
  };
}
