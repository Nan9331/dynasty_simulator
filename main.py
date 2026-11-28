#!/usr/bin/env python3
"""
架空古代家族模拟器 — API 程序方案
═══════════════════════════════════

基于 DeepSeek API 的文字 RPG 游戏引擎。
让程序做程序擅长的事（计算、存储、校验），
让 AI 做 AI 擅长的事（叙事、创意、角色扮演）。

用法：
    python main.py                  # 新游戏
    python main.py --load saves/xxx.db  # 读档
    python main.py --help           # 帮助
"""

import os
import sys
import shutil
import argparse
import yaml
from pathlib import Path

from engine.database import GameDB
from engine.turn_executor import execute_turn, init_world, handle_succession_turn
from engine.data_contracts import assert_data_contracts
from api.deepseek_client import DeepSeekClient, build_client_kwargs
from ui.terminal_renderer import (
    render_turn, render_initial_state, render_succession, render_game_over,
    console, _format_year
)
from rich.panel import Panel
from rich import box


def load_config() -> dict:
    """加载配置文件"""
    config_path = Path(__file__).parent / "config.yaml"
    if config_path.exists():
        with open(config_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    return {}


def save_game(db_path: str, save_name: str = None, saves_dir: str = "saves"):
    """存档"""
    os.makedirs(saves_dir, exist_ok=True)
    if save_name is None:
        from datetime import datetime
        save_name = datetime.now().strftime("save_%Y%m%d_%H%M%S")
    dest = os.path.join(saves_dir, f"{save_name}.db")
    shutil.copy2(db_path, dest)
    console.print(f"[green]✅ 游戏已存档至：{dest}[/green]")
    return dest


def load_save(save_path: str, db_path: str):
    """读档"""
    if not os.path.exists(save_path):
        console.print(f"[red]❌ 存档文件不存在：{save_path}[/red]")
        return False
    shutil.copy2(save_path, db_path)
    console.print(f"[green]✅ 已加载存档：{save_path}[/green]")
    return True


def list_saves(saves_dir: str = "saves"):
    """列出所有存档"""
    if not os.path.exists(saves_dir):
        console.print("[dim]暂无存档[/dim]")
        return
    
    saves = sorted(Path(saves_dir).glob("*.db"))
    if not saves:
        console.print("[dim]暂无存档[/dim]")
        return
    
    console.print("[bold]📂 可用存档：[/bold]")
    for i, save in enumerate(saves, 1):
        size = save.stat().st_size / 1024
        mtime = save.stat().st_mtime
        from datetime import datetime
        time_str = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
        console.print(f"  {i}. {save.name} ({size:.0f}KB, {time_str})")


def _remove_db_files(db_path: str):
    """删除数据库及其WAL/SHM附属文件"""
    for suffix in ("", "-wal", "-shm", "-journal"):
        f = db_path + suffix if suffix else db_path
        if os.path.exists(f):
            os.remove(f)


def start_new_game(db_path: str) -> bool:
    """删除旧数据库，准备开始新游戏。返回 True 表示确认。"""
    if os.path.exists(db_path):
        console.print("[yellow]⚠️ 当前存在进行中的游戏。[/yellow]")
        confirm = input("确定要开始新游戏吗？旧数据将被覆盖。(y/N)：").strip().lower()
        if confirm not in ("y", "yes", "是"):
            console.print("[dim]已取消。[/dim]")
            return False
        _remove_db_files(db_path)
        console.print("[green]✅ 旧游戏数据已清除。[/green]")
    return True


def handle_meta_commands(player_input: str, db: GameDB, db_path: str, 
                         api: DeepSeekClient, config: dict) -> bool:
    """
    处理元命令（非游戏操作）
    
    Returns:
        True 如果继续主循环，False 如果需要退出
    """
    cmd = player_input.strip().lower()
    
    if cmd in ("quit", "exit", "退出", "q"):
        save_game(db_path, saves_dir=config.get("game", {}).get("saves_dir", "saves"))
        api.print_cost_summary()
        return False
    
    if cmd in ("new", "新游戏", "重新开始"):
        saves_dir = config.get("game", {}).get("saves_dir", "saves")
        # 先存档当前游戏
        save_game(db_path, saves_dir=saves_dir)
        console.print("[dim]当前游戏已存档。[/dim]")
        db.close()  # 必须先关闭连接，再删除文件
        if start_new_game(db_path):
            new_db = GameDB(db_path)
            console.print("\n[bold]开始新游戏...[/bold]\n")
            init_data = init_world(new_db, api)
            render_initial_state(new_db, init_data)
            return "restart"
        # 取消：文件未删除，但连接已关闭，需让调用者重新打开
        return "restart"
    
    if cmd in ("save", "存档"):
        save_game(db_path, saves_dir=config.get("game", {}).get("saves_dir", "saves"))
        return True
    
    if cmd in ("saves", "存档列表"):
        list_saves(config.get("game", {}).get("saves_dir", "saves"))
        return True
    
    if cmd in ("cost", "成本", "费用"):
        api.print_cost_summary()
        return True
    
    if cmd in ("status", "状态"):
        from ui.terminal_renderer import render_protagonist, render_family, render_relationships
        render_protagonist(db)
        render_family(db)
        render_relationships(db)
        return True
    
    if cmd in ("tree", "族谱", "家谱"):
        from engine.succession import build_family_tree_text, register_all_existing_to_tree
        # 确保所有现有成员已注册
        register_all_existing_to_tree(db)
        tree_text = build_family_tree_text(db)
        console.print(Panel(tree_text, title="🏯 族谱", border_style="yellow"))
        return True
    
    if cmd in ("heir", "继承人", "传位"):
        from engine.succession import get_heir_candidates, format_heir_candidates, designate_heir, revoke_heir
        candidates = get_heir_candidates(db)
        console.print(Panel(
            format_heir_candidates(candidates),
            title="👑 继承人候选",
            border_style="gold1"
        ))
        if candidates:
            console.print("[dim]输入 'heir 序号' 指定继承人（如 heir 1），输入 'heir 取消' 取消指定[/dim]")
        return True
    
    if cmd.startswith(("heir ", "继承人 ")):
        from engine.succession import get_heir_candidates, designate_heir, revoke_heir
        arg = cmd.split(None, 1)[1].strip()
        if arg in ("取消", "cancel", "none"):
            ok, msg = revoke_heir(db)
        else:
            try:
                idx = int(arg) - 1
                candidates = get_heir_candidates(db)
                if 0 <= idx < len(candidates):
                    child_id = candidates[idx]["child_id"]
                    ok, msg = designate_heir(db, child_id)
                else:
                    ok, msg = False, f"序号无效，共有 {len(candidates)} 名候选人。"
            except ValueError:
                ok, msg = False, "请输入有效序号（如 heir 1）。"
        
        style = "green" if ok else "red"
        console.print(f"[{style}]{msg}[/{style}]")
        return True
    
    if cmd in ("children", "子嗣", "子女"):
        from engine.child_growth import get_growth_summary
        summary = get_growth_summary(db)
        if summary:
            console.print(Panel(summary, title="👶 子嗣成长", border_style="cyan"))
        else:
            console.print("[dim]目前没有子嗣。[/dim]")
        return True
    
    if cmd in ("help", "帮助", "?"):
        console.print(Panel(
            "[bold]游戏命令：[/bold]\n"
            "  A/B/C/D  — 选择主选项\n"
            "  A-1/A-2  — 选择子选项（如婚姻候选人）\n"
            "  自由文字  — 自由行动指令\n"
            "\n"
            "[bold]系统命令：[/bold]\n"
            "  save/存档   — 保存游戏\n"
            "  saves      — 查看存档列表\n"
            "  new/新游戏   — 开始新游戏\n"
            "  status/状态 — 查看当前状态\n"
            "  tree/族谱   — 查看家族族谱\n"
            "  heir/继承人  — 查看/指定继承人\n"
            "  children/子嗣— 查看子女成长\n"
            "  history/历代 — 查看历代家主回顾\n"
            "  dynasty/朝局 — 查看王朝大事记\n"
            "  abdicate/退位— 主动禅让家主之位\n"
            "  cost/费用   — 查看 API 成本仪表盘\n"
            "  help/帮助   — 显示此帮助\n"
            "  quit/退出   — 保存并退出",
            title="📖 帮助",
            border_style="cyan"
        ))
        return True
    
    if cmd in ("history", "历代", "历代回顾", "家族史"):
        from ui.terminal_renderer import render_generation_history
        render_generation_history(db)
        return True
    
    if cmd in ("cost", "费用", "成本", "api"):
        from ui.terminal_renderer import render_cost_dashboard
        render_cost_dashboard(api)
        return True
    
    if cmd in ("dynasty", "朝局", "王朝", "朝堂"):
        from ui.terminal_renderer import render_dynasty_event_history
        render_dynasty_event_history(db)
        return True
    
    if cmd in ("abdicate", "退位", "禅让"):
        return _handle_abdicate_command(db, db_path, api, config)
    
    return None  # 非元命令，继续处理为游戏操作


def _handle_abdicate_command(db: GameDB, db_path: str,
                             api: DeepSeekClient, config: dict):
    """处理主动退位命令。Week 3 增强：冲突检测、幼年继位。"""
    from engine.succession import (
        get_heir_candidates, format_heir_candidates,
        check_game_over, ABDICATION_MIN_AGE,
        generate_succession_conflict, resolve_succession_conflict,
        handle_young_heir
    )
    from ui.terminal_renderer import (
        render_succession_conflict, render_conflict_result, render_regency_notice
    )
    
    protagonist = db.get_protagonist()
    
    if protagonist.age < ABDICATION_MIN_AGE:
        console.print(
            f"[yellow]主角年仅{protagonist.age}岁，尚未到退位年龄"
            f"（需年满{ABDICATION_MIN_AGE}岁）。[/yellow]"
        )
        return True
    
    candidates = get_heir_candidates(db)
    if not candidates:
        is_over, reason = check_game_over(db)
        if is_over:
            console.print(f"[red]{reason}[/red]")
        else:
            console.print("[yellow]目前没有合格的女性继承人，暂时无法退位。[/yellow]")
        return True
    
    # 显示候选人
    console.print(Panel(
        format_heir_candidates(candidates),
        title="👑 继承人候选",
        border_style="gold1"
    ))
    
    console.print("[yellow]确定要禅让退位吗？[/yellow]")
    console.print("  输入候选人序号（如 1）确认退位并传位")
    console.print("  输入 [bold]取消[/bold] 放弃退位")
    
    choice = input("请选择：").strip()
    
    if choice in ("取消", "cancel", "n", "no", ""):
        console.print("[dim]已取消退位。[/dim]")
        return True
    
    try:
        idx = int(choice) - 1
        if 0 <= idx < len(candidates):
            heir_child_id = candidates[idx]["child_id"]
            heir_name = candidates[idx]["name"]
            
            # ── Week 3: 冲突检测 ──
            if len(candidates) > 1:
                conflict = generate_succession_conflict(
                    db, heir_child_id, candidates
                )
                if conflict and conflict["has_conflict"]:
                    render_succession_conflict(conflict)
                    while True:
                        c = input("请选择应对策略（A/B/C/D，或输入'取消'放弃退位）：").strip().upper()
                        if c in ("取消", "CANCEL"):
                            console.print("[dim]已取消退位。[/dim]")
                            return True
                        strategy_map = {"A": "negotiate", "B": "suppress",
                                        "C": "outsmart", "D": "yield"}
                        if c in strategy_map:
                            resolution = resolve_succession_conflict(
                                db, conflict, strategy_map[c]
                            )
                            render_conflict_result(resolution)
                            heir_child_id = resolution["new_heir_id"]
                            heir_name = (candidates[idx]["name"] 
                                        if heir_child_id == candidates[idx]["child_id"] 
                                        else conflict["challenger"]["name"])
                            break
                        console.print("[red]请输入 A、B、C、D 或 取消[/red]")
            
            # 二次确认
            confirm = input(
                f"确定传位给 {heir_name} 吗？此操作不可逆。(y/N)："
            ).strip().lower()
            if confirm not in ("y", "yes", "是"):
                console.print("[dim]已取消。[/dim]")
                return True
            
            # ── Week 3: 幼年继位检测 ──
            regency_info = handle_young_heir(db, heir_child_id)
            if regency_info["needs_regency"]:
                render_regency_notice(regency_info)
            
            # 先存档
            save_game(db_path, save_name="pre_succession",
                     saves_dir=config.get("game", {}).get("saves_dir", "saves"))
            
            # 执行传承
            _execute_succession_flow(db, api, heir_child_id, "abdication", config)
            return True
        else:
            console.print(f"[red]序号无效，共有 {len(candidates)} 名候选人。[/red]")
    except ValueError:
        console.print("[red]请输入有效序号。[/red]")
    
    return True


def _handle_death_succession(db: GameDB, api: DeepSeekClient,
                              db_path: str, config: dict):
    """
    处理主角死亡引发的强制传承。
    在游戏主循环中被调用。
    
    Week 3 增强：
      - 夺权冲突检测和解决
      - 独女继位快速通道
      - 幼年继位摄政处理
      - 传承后自动纳夫候选
    
    Returns:
        'continue' — 传承成功，继续游戏
        'game_over' — 无继承人，游戏结束
    """
    from engine.succession import (
        get_heir_candidates, format_heir_candidates,
        check_game_over, generate_succession_conflict,
        resolve_succession_conflict, handle_sole_heir,
        handle_young_heir
    )
    from ui.terminal_renderer import (
        render_succession_conflict, render_conflict_result, render_regency_notice
    )
    
    console.print()
    console.print(Panel(
        "[bold red]主角已故[/bold red]\n\n"
        "家族必须选择新的掌权者，否则将面临覆灭。",
        title="⚰️ 代际传承",
        border_style="red",
    ))
    
    # 检查是否有继承人
    candidates = get_heir_candidates(db)
    
    if not candidates:
        is_over, reason = check_game_over(db)
        if is_over:
            render_game_over(db, reason)
            return "game_over"
        else:
            # 有未成年女儿但没到年龄
            console.print(f"[yellow]{reason}[/yellow]")
            console.print("[yellow]暂时由族中长辈代为执掌，游戏继续。[/yellow]")
            return "game_over"
    
    # ── Week 3: 独女继位快速通道 ──
    sole_heir = handle_sole_heir(candidates)
    if sole_heir["is_sole_heir"]:
        console.print(f"[green]{sole_heir['narrative_hint']}[/green]")
        heir_child_id = sole_heir["heir_child_id"]
    else:
        # 检查是否有预指定继承人
        protagonist = db.get_protagonist()
        designated = None
        if protagonist.heir_designated_id:
            for c in candidates:
                if c["child_id"] == protagonist.heir_designated_id:
                    designated = c
                    break
        
        if designated:
            # ── Week 3: 夺权冲突检测 ──
            conflict = generate_succession_conflict(
                db, designated["child_id"], candidates
            )
            
            if conflict and conflict["has_conflict"]:
                # 渲染冲突
                render_succession_conflict(conflict)
                
                # 玩家选择应对策略
                while True:
                    choice = input("请选择应对策略（A/B/C/D）：").strip().upper()
                    strategy_map = {"A": "negotiate", "B": "suppress",
                                    "C": "outsmart", "D": "yield"}
                    if choice in strategy_map:
                        chosen = strategy_map[choice]
                        break
                    console.print("[red]请输入 A、B、C 或 D[/red]")
                
                # 解决冲突
                resolution = resolve_succession_conflict(db, conflict, chosen)
                render_conflict_result(resolution)
                
                # 如果有 API 额度，生成冲突叙事
                try:
                    from engine.context_builder import build_conflict_prompt
                    messages = build_conflict_prompt(db, conflict, resolution)
                    conflict_narrative = api.generate_narrative(
                        messages, temperature=0.8, max_tokens=3000
                    )
                    render_conflict_result(resolution, conflict_narrative)
                except Exception as e:
                    print(f"  ⚠️ 冲突叙事生成跳过：{e}")
                
                heir_child_id = resolution["new_heir_id"]
            elif len(candidates) == 1:
                console.print(
                    f"[green]指定继承人 {designated['name']} 将继承家主之位。[/green]"
                )
                heir_child_id = designated["child_id"]
            else:
                # 有指定且无冲突 → 展示但默认指定
                console.print(Panel(
                    format_heir_candidates(candidates),
                    title="👑 继承人候选",
                    border_style="gold1"
                ))
                console.print(
                    f"[green]已指定继承人：{designated['name']}（★）[/green]\n"
                    "按回车确认，或输入其他候选人序号选择不同继承人："
                )
                choice = input("请选择（回车确认指定继承人）：").strip()
                
                if choice == "":
                    heir_child_id = designated["child_id"]
                else:
                    try:
                        idx = int(choice) - 1
                        if 0 <= idx < len(candidates):
                            heir_child_id = candidates[idx]["child_id"]
                        else:
                            heir_child_id = designated["child_id"]
                    except ValueError:
                        heir_child_id = designated["child_id"]
        else:
            # 没有指定继承人 → 必须选择
            console.print(Panel(
                format_heir_candidates(candidates),
                title="👑 继承人候选",
                border_style="gold1"
            ))
            console.print("请选择继承人（输入序号）：")
            
            while True:
                choice = input("请选择：").strip()
                try:
                    idx = int(choice) - 1
                    if 0 <= idx < len(candidates):
                        heir_child_id = candidates[idx]["child_id"]
                        break
                    else:
                        console.print(f"[red]序号无效，请输入 1-{len(candidates)}[/red]")
                except ValueError:
                    console.print("[red]请输入有效序号。[/red]")
    
    # ── Week 3: 幼年继位检测 ──
    regency_info = handle_young_heir(db, heir_child_id)
    if regency_info["needs_regency"]:
        render_regency_notice(regency_info)
    
    # 先存档
    save_game(db_path, save_name="pre_succession",
             saves_dir=config.get("game", {}).get("saves_dir", "saves"))
    
    # 执行传承
    _execute_succession_flow(db, api, heir_child_id, "death", config)
    return "continue"


def _execute_succession_flow(db: GameDB, api: DeepSeekClient,
                              heir_child_id: int, cause: str, config: dict):
    """
    执行传承的完整流程：数据迁移 + API叙事 + 渲染 + 传承后候选生成。
    被 _handle_death_succession 和 _handle_abdicate_command 共同调用。
    
    Week 3 增强：
      - 使用事务安全版传承
      - 传承后自动生成夫郎候选（如新主角无配偶）
      - 数据验证
    """
    console.print()
    console.print("[dim]⏳ 正在执行代际传承...[/dim]")
    
    succession_summary, narrative = handle_succession_turn(
        db, api, heir_child_id, cause
    )
    
    if "error" in succession_summary:
        console.print(f"[red]❌ 传承失败：{succession_summary['error']}[/red]")
        return
    
    # 显示验证警告（如果有）
    if succession_summary.get("validation_warnings"):
        for warning in succession_summary["validation_warnings"]:
            console.print(f"[yellow]⚠️ {warning}[/yellow]")
    
    # 渲染传承场景
    show_cost = config.get("display", {}).get("show_api_cost", True)
    render_succession(db, succession_summary, narrative,
                     show_cost=show_cost, api_client=api)
    
    # ── Week 3: 传承后自动纳夫候选 ──
    from engine.succession import check_needs_spouse_candidates
    if check_needs_spouse_candidates(db):
        console.print()
        console.print("[dim]⏳ 新家主尚未婚配，正在为您物色夫郎候选...[/dim]")
        try:
            _generate_post_succession_spouses(db, api)
        except Exception as e:
            console.print(f"[yellow]⚠️ 夫郎候选生成跳过：{e}[/yellow]")
    
    # 传承后自动存档
    save_game(db.db_path,
             save_name="post_succession",
             saves_dir=config.get("game", {}).get("saves_dir", "saves"))


def _generate_post_succession_spouses(db: GameDB, api: DeepSeekClient):
    """
    传承后为新主角生成夫郎候选人。
    
    复用现有的 NPC/夫郎候选系统。
    """
    from engine.context_builder import build_post_succession_spouse_prompt
    
    messages = build_post_succession_spouse_prompt(db)
    response = api.generate_narrative(messages, temperature=0.8, max_tokens=4096)
    
    # 处理夫郎候选人数据
    candidates_data = response if isinstance(response, list) else response.get("npcs", [])
    
    if not candidates_data:
        # 尝试其他字段
        for key in ["candidates", "spouse_candidates", "characters"]:
            if key in response:
                candidates_data = response[key]
                break
    
    if not candidates_data:
        console.print("[yellow]  未能生成夫郎候选，可在后续回合中自然产生。[/yellow]")
        return
    
    meta = db.get_game_meta()
    protagonist = db.get_protagonist()
    
    for cd in candidates_data[:3]:
        try:
            db.conn.execute(
                """INSERT INTO spouse_candidates (
                    name, age, appearance, ability, personality,
                    family_info, rank_offered, match_score, advantages, disadvantages,
                    turn_generated
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    cd.get("name", "无名"),
                    cd.get("age", max(14, protagonist.age - 3)),
                    cd.get("appearance", 50),
                    cd.get("ability", 50),
                    cd.get("personality", ""),
                    cd.get("family_info", ""),
                    cd.get("rank_offered", "正夫"),
                    cd.get("match_score", 50),
                    cd.get("advantages", ""),
                    cd.get("disadvantages", ""),
                    meta.current_turn,
                )
            )
        except Exception as e:
            print(f"  ⚠️ 候选人写入失败：{e}")
    
    db.conn.commit()
    
    # 渲染候选人概要
    count = min(3, len(candidates_data))
    names = [cd.get("name", "?") for cd in candidates_data[:3]]
    console.print(
        f"[green]  ✅ 已物色{count}位夫郎候选：{'、'.join(names)}[/green]"
    )
    console.print(
        "[dim]  在下一回合选项中可以查看详情并选择议亲。[/dim]"
    )


def main():
    """游戏主入口"""
    # 解析命令行参数
    parser = argparse.ArgumentParser(description="架空古代家族模拟器 — API 程序方案")
    parser.add_argument("--load", type=str, help="读取存档文件路径")
    parser.add_argument("--new", action="store_true", help="开始新游戏（覆盖当前存档）")
    parser.add_argument("--db", type=str, help="指定数据库路径")
    parser.add_argument("--api-key", type=str, help="DeepSeek API Key")
    parser.add_argument("--debug", action="store_true", help="开启调试模式（保存原始 API 输出）")
    args = parser.parse_args()

    # 数据契约自检：数据文件缺失/契约破坏时直接退出（fail-fast）
    assert_data_contracts()

    # 加载配置
    config = load_config()
    
    # 数据库路径
    db_path = args.db or config.get("game", {}).get("db_path", "game.db")
    
    # --new 强制新游戏
    if args.new:
        _remove_db_files(db_path)
    
    # 读档
    if args.load:
        load_save(args.load, db_path)
    
    # API 客户端（支持多提供商切换）
    api_config = config.get("api", {})
    
    # 解析提供商
    provider = os.environ.get("API_PROVIDER", "").strip().lower()
    if not provider:
        provider = api_config.get("provider", "deepseek").strip().lower()
    provider_config = api_config.get(provider, {})
    if not provider_config:
        provider = "deepseek"
        provider_config = api_config.get("deepseek", {})
    
    # 解析 API Key
    api_key_env_map = {"deepseek": "DEEPSEEK_API_KEY", "fireworks": "FIREWORKS_API_KEY"}
    env_key_name = api_key_env_map.get(provider, f"{provider.upper()}_API_KEY")
    api_key = (args.api_key
               or os.environ.get(env_key_name, "")
               or provider_config.get("api_key", "")
               or api_config.get("api_key", "")
               or os.environ.get("DEEPSEEK_API_KEY", ""))
    if not api_key:
        console.print(f"[red]❌ 未设置 {provider.upper()} API Key[/red]")
        console.print("请通过以下方式之一设置：")
        console.print(f"  1. 环境变量：export {env_key_name}=your-key")
        console.print("  2. config.yaml 中对应提供商配置")
        console.print("  3. 命令行参数：--api-key your-key")
        sys.exit(1)
    
    api = DeepSeekClient(**build_client_kwargs(
        api_config, provider, provider_config, api_key, debug=args.debug,
    ))
    
    # 初始化数据库（含损坏恢复）
    try:
        db = GameDB(db_path)
    except Exception as e:
        console.print(f"[yellow]⚠️ 数据库打开失败（{e}），正在清理残留文件并重建...[/yellow]")
        _remove_db_files(db_path)
        db = GameDB(db_path)
    
    # 欢迎画面
    console.print()
    console.print(Panel(
        "[bold]🏯 架空古代家族模拟器[/bold]\n"
        "[dim]女尊男卑·世代经营 | API 程序方案 v1.0[/dim]",
        style="bold cyan",
        box=box.DOUBLE_EDGE
    ))
    
    # 新游戏初始化
    if db.is_new_game():
        # 检查是否有存档可加载
        saves_dir = config.get("game", {}).get("saves_dir", "saves")
        saves_list = sorted(Path(saves_dir).glob("*.db")) if os.path.exists(saves_dir) else []
        
        if saves_list:
            # 有存档，给玩家选择
            console.print()
            console.print("  [bold]1[/bold]. 开始新游戏")
            console.print("  [bold]2[/bold]. 读取存档")
            console.print()
            
            choice = input("请选择 (1/2，默认1)：").strip()
            
            if choice == "2":
                list_saves(saves_dir)
                save_input = input("请输入编号或存档文件名（或回车取消）：").strip()
                loaded = False
                if save_input:
                    try:
                        idx = int(save_input) - 1
                        if 0 <= idx < len(saves_list):
                            save_path = str(saves_list[idx])
                        else:
                            console.print(f"[red]❌ 编号超出范围（1-{len(saves_list)}）[/red]")
                            save_path = None
                    except ValueError:
                        save_path = os.path.join(saves_dir, save_input)
                        if not save_path.endswith(".db"):
                            save_path += ".db"
                    
                    if save_path and load_save(save_path, db_path):
                        db.close()
                        db = GameDB(db_path)
                        loaded = True
                
                if loaded:
                    meta = db.get_game_meta()
                    console.print(f"\n[bold]继续游戏 — {meta.dynasty_name}·{meta.era_name}{_format_year(meta.current_year)}（第{meta.current_turn}回合）[/bold]\n")
                    from ui.terminal_renderer import render_protagonist, render_family
                    render_protagonist(db)
                    render_family(db)
                    
                    # 显示当前选项
                    options = db.get_turn_options(meta.current_turn)
                    if options:
                        console.print()
                        from rich.rule import Rule as RichRule
                        console.print(RichRule("🎯 当前选项", style="red"))
                        for opt in options:
                            label = opt.get("label", "?")
                            title = opt.get("title", "")
                            desc = opt.get("description", "")
                            risk = opt.get("risk", "")
                            reward = opt.get("reward", "")
                            is_sub = opt.get("is_sub_option", False) or "-" in str(label)
                            indent = "     " if is_sub else "  "
                            console.print(f"{indent}[bold red]{label}[/bold red]. [bold]{title}[/bold]")
                            if desc:
                                console.print(f"{indent}   {desc}")
                            if risk or reward:
                                console.print(f"{indent}   [yellow]⚠ {risk}[/yellow] | [green]✦ {reward}[/green]")
                            console.print()
                else:
                    # 取消或加载失败，开始新游戏
                    console.print("\n[bold]开始新游戏...[/bold]\n")
                    init_data = init_world(db, api)
                    render_initial_state(db, init_data)
            else:
                # 选择新游戏
                console.print("\n[bold]开始新游戏...[/bold]\n")
                init_data = init_world(db, api)
                render_initial_state(db, init_data)
        else:
            # 无存档，直接开新游戏
            console.print("\n[bold]开始新游戏...[/bold]\n")
            init_data = init_world(db, api)
            render_initial_state(db, init_data)
    else:
        # 已有存档，显示菜单
        meta = db.get_game_meta()
        console.print(f"\n[dim]检测到进行中的游戏：{meta.dynasty_name}·{meta.era_name}{_format_year(meta.current_year)}（第{meta.current_turn}回合）[/dim]")
        console.print()
        console.print("  [bold]1[/bold]. 继续游戏")
        console.print("  [bold]2[/bold]. 开始新游戏")
        console.print("  [bold]3[/bold]. 读取存档")
        console.print()
        
        choice = input("请选择 (1/2/3，默认1)：").strip()
        
        new_game_started = False  # 跟踪是否刚初始化了新游戏（避免选项重复显示）
        
        if choice == "2":
            db.close()  # 必须先关闭连接，再删除文件
            if start_new_game(db_path):
                db = GameDB(db_path)
                console.print("\n[bold]开始新游戏...[/bold]\n")
                init_data = init_world(db, api)
                render_initial_state(db, init_data)
                new_game_started = True
            else:
                # 取消，重新打开旧数据库继续游戏
                db = GameDB(db_path)
                meta = db.get_game_meta()
                console.print(f"\n[bold]继续游戏 — {meta.dynasty_name}·{meta.era_name}{_format_year(meta.current_year)}（第{meta.current_turn}回合）[/bold]\n")
                from ui.terminal_renderer import render_protagonist, render_family
                render_protagonist(db)
                render_family(db)
        
        elif choice == "3":
            saves_dir = config.get("game", {}).get("saves_dir", "saves")
            saves_list = sorted(Path(saves_dir).glob("*.db")) if os.path.exists(saves_dir) else []
            list_saves(saves_dir)
            if not saves_list:
                console.print("[dim]没有可用存档。[/dim]")
            else:
                save_input = input("请输入编号或存档文件名（或回车取消）：").strip()
                if save_input:
                    # 支持按编号选择
                    try:
                        idx = int(save_input) - 1
                        if 0 <= idx < len(saves_list):
                            save_path = str(saves_list[idx])
                        else:
                            console.print(f"[red]❌ 编号超出范围（1-{len(saves_list)}）[/red]")
                            save_path = None
                    except ValueError:
                        # 按文件名选择
                        save_path = os.path.join(saves_dir, save_input)
                        if not save_path.endswith(".db"):
                            save_path += ".db"
                    
                    if save_path and load_save(save_path, db_path):
                        db.close()
                        db = GameDB(db_path)
            
            meta = db.get_game_meta()
            console.print(f"\n[bold]继续游戏 — {meta.dynasty_name}·{meta.era_name}{_format_year(meta.current_year)}（第{meta.current_turn}回合）[/bold]\n")
            from ui.terminal_renderer import render_protagonist, render_family
            render_protagonist(db)
            render_family(db)
        
        else:
            # 默认继续
            console.print(f"\n[bold]继续游戏 — {meta.dynasty_name}·{meta.era_name}{_format_year(meta.current_year)}（第{meta.current_turn}回合）[/bold]\n")
            from ui.terminal_renderer import render_protagonist, render_family
            render_protagonist(db)
            render_family(db)
        
        # 显示当前可用选项（仅在非新游戏时，因为 render_initial_state 已经显示过了）
        if not new_game_started:
            meta = db.get_game_meta()
            options = db.get_turn_options(meta.current_turn)
            if options:
                console.print()
                from rich.rule import Rule
                console.print(Rule("🎯 当前选项", style="red"))
                for opt in options:
                    label = opt.get("label", "?")
                    title = opt.get("title", "")
                    desc = opt.get("description", "")
                    risk = opt.get("risk", "")
                    reward = opt.get("reward", "")
                    is_sub = opt.get("is_sub_option", False) or "-" in str(label)
                    indent = "     " if is_sub else "  "
                    console.print(f"{indent}[bold red]{label}[/bold red]. [bold]{title}[/bold]")
                    if desc:
                        console.print(f"{indent}   {desc}")
                    if risk or reward:
                        console.print(f"{indent}   [yellow]⚠ {risk}[/yellow] | [green]✦ {reward}[/green]")
                    console.print()
    
    # ═══ 游戏主循环 ═══
    show_cost = config.get("display", {}).get("show_api_cost", True)
    
    # P3-C: 初始化王朝事件生成器（加载冷却计时器）
    try:
        from engine.dynasty_events import get_dynasty_event_generator
        dynasty_gen = get_dynasty_event_generator()
        dynasty_gen.load_cooldowns_from_db(db)
    except Exception:
        pass
    
    while True:
        try:
            console.print()
            # 构建动态选项提示
            meta = db.get_game_meta()
            current_options = db.get_turn_options(meta.current_turn)
            if current_options:
                labels = [opt.get("label", "?") for opt in current_options]
                labels_str = "/".join(labels)
            else:
                labels_str = "A/B/C/D"
            player_input = input(f"🎮 请输入选择（{labels_str} 或自由指令，help 查看帮助）：").strip()
            
            if not player_input:
                continue
            
            # 处理元命令
            meta_result = handle_meta_commands(player_input, db, db_path, api, config)
            if meta_result is False:
                break  # 退出
            if meta_result == "restart":
                # 新游戏已初始化，重新打开数据库
                db = GameDB(db_path)
                # P3-C: 重置王朝事件生成器
                try:
                    from engine.dynasty_events import reset_dynasty_event_generator
                    reset_dynasty_event_generator()
                except Exception:
                    pass
                continue
            if meta_result is True:
                continue  # 元命令已处理，继续循环
            
            # 执行游戏回合
            console.print()
            console.print("[dim]⏳ 正在处理回合...[/dim]")
            
            turn_result, narrative = execute_turn(db, api, player_input)
            render_turn(db, turn_result, narrative, show_cost=show_cost, api_client=api)
            
            # ── Phase 3: 传承触发检测 ──
            succession_signal = getattr(turn_result, 'succession_trigger', '')
            if succession_signal == "death":
                result = _handle_death_succession(db, api, db_path, config)
                if result == "game_over":
                    # Game Over 状态：只允许 new/quit
                    console.print("[dim]输入 new 开始新游戏，或 quit 退出。[/dim]")
                    # 继续循环，让 handle_meta_commands 处理 new/quit
            # abdication 只是提示，不强制（玩家可用 abdicate 命令触发）
            
        except KeyboardInterrupt:
            console.print("\n\n[yellow]游戏中断，正在保存...[/yellow]")
            save_game(db_path, saves_dir=config.get("game", {}).get("saves_dir", "saves"))
            api.print_cost_summary()
            break
        
        except Exception as e:
            console.print(f"\n[red]❌ 发生错误：{e}[/red]")
            console.print("[dim]游戏状态已自动保存在数据库中，可安全继续。[/dim]")
            import traceback
            traceback.print_exc()
            
            # 自动存档
            save_game(db_path, save_name="autosave", 
                     saves_dir=config.get("game", {}).get("saves_dir", "saves"))
    
    db.close()
    console.print("\n[bold cyan]感谢游玩！👋[/bold cyan]\n")


if __name__ == "__main__":
    main()
