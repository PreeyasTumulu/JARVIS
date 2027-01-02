"""The tools Jarvis exposes to the model. Add new tools here."""

from __future__ import annotations

from jarvis.tools.apps.commands import app_command
from jarvis.tools.apps.docker import docker_list, docker_logs, docker_start, docker_stop
from jarvis.tools.apps.docker_run import docker_run_code
from jarvis.tools.apps.docker_up import docker_up
from jarvis.tools.apps.tools import close_app, focus_app, open_app, schedule_app
from jarvis.tools.apps.vscode import vscode_open
from jarvis.tools.briefing import briefing
from jarvis.tools.browser.tools import browser_click, browser_open, browser_read, browser_type
from jarvis.tools.calendar.entry import add_event, move_event, save_event
from jarvis.tools.calendar.tools import calendar_events
from jarvis.tools.chat_window import open_chat
from jarvis.tools.data.crypto import crypto_price
from jarvis.tools.data.currency import convert_currency
from jarvis.tools.data.market import market_data
from jarvis.tools.data.units import convert_units
from jarvis.tools.data.weather import weather
from jarvis.tools.dev.claude_app import claude_app, claude_chat
from jarvis.tools.dev.claude_code import claude_ask, claude_open, claude_sessions, claude_stop
from jarvis.tools.dev.claude_desktop import claude_new
from jarvis.tools.dev.git import git_changes, git_commit, git_push
from jarvis.tools.dev.ssh import ssh_connect
from jarvis.tools.files.moving import (
    make_folder,
    move_files,
    rename_file,
    sort_files,
    undo_files,
)
from jarvis.tools.files.recycle import empty_recycle_bin
from jarvis.tools.files.tools import find_file, get_selected_file, open_file, read_file
from jarvis.tools.interaction import ask_user, speak
from jarvis.tools.link import link_phone, linked_phones, unlink_phone
from jarvis.tools.mail.compose import save_email_address, send_email, write_email
from jarvis.tools.mail.tools import read_email, read_mail, reply_email
from jarvis.tools.media.lyrics import show_lyrics
from jarvis.tools.media.spotify import play_spotify
from jarvis.tools.meetings import meeting_notes, start_notes, stop_notes
from jarvis.tools.memory import forget, list_memories, remember
from jarvis.tools.messaging.calls import call_contact, hang_up
from jarvis.tools.messaging.chats import (
    whatsapp_learn_names,
    whatsapp_open,
    whatsapp_read,
    whatsapp_reply,
)
from jarvis.tools.messaging.tools import send_whatsapp
from jarvis.tools.news import ai_news
from jarvis.tools.notes import open_notes, read_notes, take_note
from jarvis.tools.notifications.tools import read_notifications
from jarvis.tools.office.calculator import calculator_show
from jarvis.tools.office.excel import (
    sheet_chart,
    sheet_highlight,
    sheet_sort,
    sheet_total,
    undo_sheet,
)
from jarvis.tools.office.sheets import add_sheet_row
from jarvis.tools.phone import notify_phone, ring_phone, send_to_phone
from jarvis.tools.recall import forget_history, recall
from jarvis.tools.registry import Registry
from jarvis.tools.system.arithmetic import calculate
from jarvis.tools.system.clipboard import (
    clipboard_forget,
    clipboard_history,
    clipboard_read,
    clipboard_restore,
    clipboard_write,
)
from jarvis.tools.system.clock import tell_time
from jarvis.tools.system.controls import lock_screen, screenshot, set_brightness, set_volume
from jarvis.tools.system.focus import focus_end, focus_start, focus_status
from jarvis.tools.system.hello import show_around
from jarvis.tools.system.listening import hands_free
from jarvis.tools.system.media import media_control, now_playing
from jarvis.tools.system.modes import end_mode, start_mode
from jarvis.tools.system.pc import (
    arrange_window,
    keep_awake,
    open_settings,
    pc_status,
    power,
    set_theme,
)
from jarvis.tools.system.reminders import (
    cancel_reminder,
    list_reminders,
    set_reminder,
    set_timer,
)
from jarvis.tools.system.switches import set_microphone, set_wireless, take_photo
from jarvis.tools.system.tasks import list_tasks, stop_task
from jarvis.tools.system.update import check_for_update, update_jarvis
from jarvis.tools.system.voice import (
    forget_my_voice,
    hear_better,
    learn_my_voice,
    understand_hindi,
)
from jarvis.tools.ui.across import work_across_apps
from jarvis.tools.ui.operate import operate_app
from jarvis.tools.ui.show_how import show_me_how
from jarvis.tools.ui.tools import (
    click,
    drag,
    press_keys,
    read_screen,
    read_window_text,
    scroll,
    set_control,
    type_text,
)
from jarvis.tools.vision import look_at_screen
from jarvis.tools.web.browser import open_url
from jarvis.tools.web.fetch import fetch_page
from jarvis.tools.web.search import web_search
from jarvis.tools.web.sites import search_here, search_site
from jarvis.tools.web.tabs import browser_tab
from jarvis.tools.web.youtube import play_youtube, video_control
from jarvis.tools.writing import improve_prompt, rewrite_selection


def build_registry() -> Registry:
    return Registry(
        [
            open_app,
            focus_app,
            close_app,
            schedule_app,
            take_note,
            start_notes,
            stop_notes,
            meeting_notes,
            read_notes,
            open_notes,
            add_sheet_row,
            sheet_total,
            sheet_sort,
            sheet_highlight,
            sheet_chart,
            undo_sheet,
            calculator_show,
            find_file,
            open_file,
            read_file,
            get_selected_file,
            move_files,
            rename_file,
            make_folder,
            sort_files,
            undo_files,
            empty_recycle_bin,
            vscode_open,
            app_command,
            docker_list,
            docker_logs,
            docker_start,
            docker_stop,
            docker_up,
            docker_run_code,
            git_changes,
            git_commit,
            git_push,
            ssh_connect,
            claude_new,
            claude_app,
            claude_chat,
            claude_open,
            claude_sessions,
            claude_ask,
            claude_stop,
            play_spotify,
            look_at_screen,
            rewrite_selection,
            improve_prompt,
            hands_free,
            show_around,
            check_for_update,
            update_jarvis,
            link_phone,
            linked_phones,
            unlink_phone,
            list_tasks,
            stop_task,
            learn_my_voice,
            forget_my_voice,
            understand_hindi,
            hear_better,
            ai_news,
            web_search,
            search_site,
            search_here,
            play_youtube,
            video_control,
            open_url,
            browser_tab,
            fetch_page,
            market_data,
            crypto_price,
            convert_currency,
            convert_units,
            weather,
            set_volume,
            set_brightness,
            set_wireless,
            set_microphone,
            take_photo,
            media_control,
            now_playing,
            show_lyrics,
            lock_screen,
            tell_time,
            screenshot,
            arrange_window,
            set_theme,
            keep_awake,
            pc_status,
            open_settings,
            power,
            start_mode,
            end_mode,
            clipboard_read,
            clipboard_write,
            clipboard_history,
            clipboard_restore,
            clipboard_forget,
            focus_start,
            focus_end,
            focus_status,
            calculate,
            set_timer,
            set_reminder,
            list_reminders,
            cancel_reminder,
            type_text,
            click,
            set_control,
            drag,
            press_keys,
            scroll,
            operate_app,
            work_across_apps,
            show_me_how,
            read_window_text,
            read_screen,
            browser_open,
            browser_read,
            browser_click,
            browser_type,
            send_whatsapp,
            whatsapp_open,
            whatsapp_read,
            whatsapp_reply,
            whatsapp_learn_names,
            call_contact,
            hang_up,
            ring_phone,
            notify_phone,
            send_to_phone,
            read_notifications,
            read_mail,
            read_email,
            reply_email,
            write_email,
            send_email,
            save_email_address,
            calendar_events,
            add_event,
            move_event,
            save_event,
            remember,
            list_memories,
            forget,
            recall,
            forget_history,
            briefing,
            open_chat,
            speak,
            ask_user,
        ]
    )
