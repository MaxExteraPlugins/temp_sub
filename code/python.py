# -*- coding: utf-8 -*-
from typing import Any, List, Optional, Dict
import json
import threading
import time
import datetime
import traceback

from org.telegram.tgnet import TLRPC
from org.telegram.messenger import MessagesController, UserConfig, AndroidUtilities, ChatObject


def _tl_cls_compat(*names):
    from java import jclass as _jc
    for _n in names:
        try:
            _c = _jc(_n)
            if _c is not None:
                return _c
        except Exception:
            pass
    return None


def _tl_new_compat(*names):
    _c = _tl_cls_compat(*names)
    if _c is None:
        return None
    try:
        return _c()
    except Exception:
        return None

from base_plugin import BasePlugin, AppEvent, MenuItemData, MenuItemType, MethodHook
from client_utils import send_request, RequestCallback, run_on_queue, get_last_fragment, PLUGINS_QUEUE
from android_utils import run_on_ui_thread, OnClickListener, OnLongClickListener
from hook_utils import find_class, get_private_field
from ui.settings import Header, Input, Text, Switch, Divider
from ui.alert import AlertDialogBuilder
from ui.bulletin import BulletinHelper

__id__          = "temp_sub"
__name__        = "TempSub"
__description__ = "Временные подписки на каналы с автоматической отпиской по расписанию."
__author__      = "@itNotMax - @MaxExteraPlugins"
__version__ = "3.2.4"
__icon__        = "MaxExteraPluginsStickers/5"
__min_version__ = "13.1.1"
__app_version__ = ">=12.1.1"
__sdk_version__ = ">=1.4.3.3"

BUTTON_TAG = "tempsub_join_button"
BUTTON_IOS_TAG = "tempsub_ios_button"
SPLIT_APPLIED_TAG = "tempsub_split_applied"

# view id -> applied inline-icon text signature (join bar without free space)
_inline_states = {}

_check_task_scheduled = False
_editing_channel_id = None
_button_refs = {}
_attached_click_ids = set()
_leaving_channel_ids = set()
_dex_bridge = None


class _DexBridge:
    def __init__(self):
        self._cls = None
        self._loaded = False
        self._method_cache = {}

    def ensure_loaded(self):
        if self._loaded and self._cls is not None:
            return True
        try:
            import base64
            import zlib
            from java.nio import ByteBuffer
            from dalvik.system import InMemoryDexClassLoader
            from org.telegram.messenger import ApplicationLoader

            _dex_b64 = globals().get("_DEX_PAYLOAD")
            if _dex_b64:
                dex_bytes = zlib.decompress(base64.b64decode(_dex_b64))
            else:
                with open(__file__, "r", encoding="utf-8") as f:
                    src = f.read()

                begin_marker = "# __DEX_" + "BEGIN__"
                end_marker = "# __DEX_" + "END__"
                if begin_marker not in src or end_marker not in src:
                    return False

                block = src.split(begin_marker, 1)[1].split(end_marker, 1)[0]
                b64_lines = []
                if "_DEX_PAYLOAD" in block:
                    import ast
                    for node in ast.parse(block.strip()).body:
                        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_DEX_PAYLOAD" for t in node.targets):
                            val = ast.literal_eval(node.value) or ""
                            if val:
                                b64_lines.append(val)
                if not b64_lines:
                    return False

                dex_bytes = zlib.decompress(base64.b64decode("".join(b64_lines)))
            buf = ByteBuffer.wrap(dex_bytes)
            parent_cl = ApplicationLoader.getClass().getClassLoader()
            loader = InMemoryDexClassLoader(buf, parent_cl)
            self._cls = loader.loadClass("com.exteraplugins.temp_sub.Main")
            self._method_cache = {}
            for m in self._cls.getMethods():
                self._method_cache[(str(m.getName()), len(m.getParameterTypes()))] = m
            self._cls.getMethod("load").invoke(None)
            self._loaded = True
            return True
        except Exception:
            return False

    def call(self, method_name, *args):
        if not self.ensure_loaded():
            return None
        try:
            m = self._method_cache.get((method_name, len(args)))
            if m is not None:
                return m.invoke(None, *args)
        except Exception:
            pass
        return None

    def unload(self):
        if self._loaded and self._cls is not None:
            try:
                m = self._method_cache.get(("unload", 0))
                if m is not None:
                    m.invoke(None)
            except Exception:
                pass
        self._loaded = False
        self._cls = None
        self._method_cache = {}

    def get_field(self, field_name, default=None):
        if not self.ensure_loaded():
            return default
        try:
            f = self._cls.getField(field_name)
            return f.get(None)
        except Exception:
            return default


def _get_dex():
    global _dex_bridge
    if _dex_bridge is None:
        _dex_bridge = _DexBridge()
    return _dex_bridge


def _activity():
    f = get_last_fragment()
    if f:
        try:
            return f.getParentActivity()
        except:
            pass
    return None


def _log_err(plugin_ref, tag):
    try:
        plugin_ref.log(tag + ": " + traceback.format_exc())
    except Exception:
        pass


# ============================================================
# Material Design 3 (M3 / Material You) Python UI Helpers
# Pure Python bit-shifting (Chaquopy-safe: no Color.red/rgb)
# ============================================================

def _to_jint(c):
    c = int(c) & 0xFFFFFFFF
    return c - 0x100000000 if c >= 0x80000000 else c


def _m3_blend(c1, c2, ratio):
    c1 = int(c1) & 0xFFFFFFFF
    c2 = int(c2) & 0xFFFFFFFF
    inv = 1.0 - float(ratio)
    r1, g1, b1 = (c1 >> 16) & 0xFF, (c1 >> 8) & 0xFF, c1 & 0xFF
    r2, g2, b2 = (c2 >> 16) & 0xFF, (c2 >> 8) & 0xFF, c2 & 0xFF
    r = max(0, min(255, int(r1 * inv + r2 * ratio)))
    g = max(0, min(255, int(g1 * inv + g2 * ratio)))
    b = max(0, min(255, int(b1 * inv + b2 * ratio)))
    return 0xFF000000 | (r << 16) | (g << 8) | b


def _m3_with_alpha(c, alpha_byte):
    return _to_jint((int(c) & 0x00FFFFFF) | ((int(alpha_byte) & 0xFF) << 24))


def _m3_haptic(view):
    try:
        from android.view import HapticFeedbackConstants
        if view is not None:
            view.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP)
    except Exception:
        pass


def _m3_nav_bottom():
    try:
        return max(0, int(AndroidUtilities.navigationBarHeight))
    except Exception:
        return 0


class _M3Palette:
    @staticmethod
    def _sys_color(ctx, name, fallback):
        try:
            from android.os import Build
            if ctx is not None and int(Build.VERSION.SDK_INT) >= 31:
                res_id = ctx.getResources().getIdentifier(name, "color", "android")
                if res_id != 0:
                    return int(ctx.getColor(res_id)) & 0xFFFFFFFF
        except Exception:
            pass
        return fallback

    @classmethod
    def resolve(cls, ctx=None):
        is_dark = False
        try:
            from org.telegram.ui.ActionBar import Theme
            is_dark = bool(Theme.isCurrentThemeDark())
        except Exception:
            pass
        if ctx is None:
            try:
                from org.telegram.messenger import ApplicationLoader
                ctx = ApplicationLoader.applicationContext
            except Exception:
                ctx = None
        return cls(ctx, is_dark)

    def __init__(self, ctx, is_dark):
        self.dark = is_dark
        sc = self._sys_color
        if is_dark:
            n900 = sc(ctx, "system_neutral1_900", 0xFF191C20)
            n800 = sc(ctx, "system_neutral1_800", 0xFF2E3135)
            n1000 = sc(ctx, "system_neutral1_1000", 0xFF0C0E12)
            n100 = sc(ctx, "system_neutral1_100", 0xFFE2E2E9)
            nv200 = sc(ctx, "system_neutral2_200", 0xFFC4C6D0)
            nv400 = sc(ctx, "system_neutral2_400", 0xFF8E9099)
            nv700 = sc(ctx, "system_neutral2_700", 0xFF44474F)

            self.surface = _to_jint(_m3_blend(n900, n1000, 0.55))
            self.surface_container_low = _to_jint(_m3_blend(n900, n1000, 0.25))
            self.surface_container = _to_jint(n900)
            self.surface_container_high = _to_jint(_m3_blend(n900, n800, 0.45))
            self.surface_container_highest = _to_jint(_m3_blend(n900, n800, 0.85))

            self.primary = _to_jint(sc(ctx, "system_accent1_200", 0xFFB0C6FF))
            self.on_primary = _to_jint(sc(ctx, "system_accent1_800", 0xFF002D6E))
            self.primary_container = _to_jint(sc(ctx, "system_accent1_700", 0xFF28437F))
            self.on_primary_container = _to_jint(sc(ctx, "system_accent1_100", 0xFFD9E2FF))

            self.secondary_container = _to_jint(sc(ctx, "system_accent2_700", 0xFF3E4759))
            self.on_secondary_container = _to_jint(sc(ctx, "system_accent2_100", 0xFFDAE2F9))

            self.error_container = _to_jint(0xFF5C1A1B)
            self.on_error_container = _to_jint(0xFFFFDAD6)

            self.on_surface = _to_jint(n100)
            self.on_surface_variant = _to_jint(nv200)
            self.outline = _to_jint(nv400)
            self.outline_variant = _to_jint(nv700)

            self.urgent_fg = _to_jint(0xFFFF8982)
            self.urgent_bg = _to_jint(0x33EF4444)
            self.soon_fg = _to_jint(0xFFFFB25E)
            self.soon_bg = _to_jint(0x2EFF9500)
            self.normal_fg = _to_jint(0xFF5EE0A0)
            self.normal_bg = _to_jint(0x2834D399)
        else:
            n10 = sc(ctx, "system_neutral1_10", 0xFFFBFBFF)
            n50 = sc(ctx, "system_neutral1_50", 0xFFF0F1F8)
            n100 = sc(ctx, "system_neutral1_100", 0xFFE3E5EE)
            n900 = sc(ctx, "system_neutral1_900", 0xFF1A1B20)
            nv700 = sc(ctx, "system_neutral2_700", 0xFF45464F)
            nv500 = sc(ctx, "system_neutral2_500", 0xFF757780)
            nv200 = sc(ctx, "system_neutral2_200", 0xFFC5C6D0)

            self.surface = _to_jint(_m3_blend(n10, n50, 0.25))
            self.surface_container_low = _to_jint(_m3_blend(n10, n50, 0.55))
            self.surface_container = _to_jint(n50)
            self.surface_container_high = _to_jint(_m3_blend(n50, n100, 0.50))
            self.surface_container_highest = _to_jint(n100)

            self.primary = _to_jint(sc(ctx, "system_accent1_600", 0xFF3E5AA9))
            self.on_primary = _to_jint(0xFFFDFDFF)
            self.primary_container = _to_jint(sc(ctx, "system_accent1_100", 0xFFD9E2FF))
            self.on_primary_container = _to_jint(sc(ctx, "system_accent1_900", 0xFF001945))

            self.secondary_container = _to_jint(sc(ctx, "system_accent2_100", 0xFFDAE2F9))
            self.on_secondary_container = _to_jint(sc(ctx, "system_accent2_900", 0xFF131C2B))

            self.error_container = _to_jint(0xFFFCE4E4)
            self.on_error_container = _to_jint(0xFF8C1D18)

            self.on_surface = _to_jint(n900)
            self.on_surface_variant = _to_jint(nv700)
            self.outline = _to_jint(nv500)
            self.outline_variant = _to_jint(nv200)

            self.urgent_fg = _to_jint(0xFFB3261E)
            self.urgent_bg = _to_jint(0x22DC2626)
            self.soon_fg = _to_jint(0xFFC25E00)
            self.soon_bg = _to_jint(0x1FED6C02)
            self.normal_fg = _to_jint(0xFF147A4B)
            self.normal_bg = _to_jint(0x1E10B981)


def _m3_shape(bg_color, top_r_dp, bot_r_dp, stroke_color=0):
    from android.graphics.drawable import GradientDrawable
    dp = AndroidUtilities.dp
    gd = GradientDrawable()
    gd.setColor(_to_jint(bg_color))
    t_r = float(dp(top_r_dp))
    b_r = float(dp(bot_r_dp))
    if top_r_dp == bot_r_dp:
        gd.setCornerRadius(t_r)
    else:
        gd.setCornerRadii([t_r, t_r, t_r, t_r, b_r, b_r, b_r, b_r])
    if stroke_color:
        gd.setStroke(dp(1), _to_jint(stroke_color))
    return gd


def _m3_ripple(bg_color, ripple_color, top_r_dp, bot_r_dp, stroke_color=0):
    from android.graphics.drawable import GradientDrawable, RippleDrawable
    from android.content.res import ColorStateList
    dp = AndroidUtilities.dp
    t_r = float(dp(top_r_dp))
    b_r = float(dp(bot_r_dp))

    content = _m3_shape(bg_color, top_r_dp, bot_r_dp, stroke_color)

    mask = GradientDrawable()
    mask.setColor(_to_jint(0xFFFFFFFF))
    if top_r_dp == bot_r_dp:
        mask.setCornerRadius(t_r)
    else:
        mask.setCornerRadii([t_r, t_r, t_r, t_r, b_r, b_r, b_r, b_r])

    return RippleDrawable(ColorStateList.valueOf(_to_jint(ripple_color)), content, mask)


def _m3_switch_view(ctx, pal, checked):
    from android.widget import FrameLayout
    from android.view import View, Gravity
    dp = AndroidUtilities.dp
    track = FrameLayout(ctx)
    track.setLayoutParams(FrameLayout.LayoutParams(dp(48), dp(28)))
    track_bg = pal.primary if checked else pal.surface_container_highest
    track_stroke = 0 if checked else pal.outline
    track.setBackground(_m3_shape(track_bg, 999, 999, track_stroke))

    thumb = View(ctx)
    thumb_sz = dp(20 if checked else 14)
    thumb_lp = FrameLayout.LayoutParams(thumb_sz, thumb_sz)
    thumb_lp.gravity = Gravity.CENTER_VERTICAL | (Gravity.RIGHT if checked else Gravity.LEFT)
    if checked:
        thumb_lp.rightMargin = dp(4)
    else:
        thumb_lp.leftMargin = dp(7)
    thumb.setBackground(_m3_shape(pal.on_primary if checked else pal.outline, 999, 999, 0))
    track.addView(thumb, thumb_lp)
    return track


def _m3_make_input(ctx, pal, hint_text):
    from android.widget import EditText
    dp = AndroidUtilities.dp
    et = EditText(ctx)
    et.setHint(hint_text)
    et.setSingleLine(True)
    et.setTextSize(15.0)
    et.setTextColor(pal.on_surface)
    et.setHintTextColor(pal.on_surface_variant)
    et.setBackground(_m3_shape(pal.surface_container_high, 12, 12, pal.outline_variant))
    et.setPadding(dp(14), dp(12), dp(14), dp(12))
    return et



# ============================================================
# MaxExteraPlugins Shared Author & Channel Subscription Module
# ============================================================
class AuthorChannelHelper:
    GLOBAL_PREFS_NAME = "max_extera_plugins_global"
    HINT_TAG = "mep_sub_hint_cell"

    DEFAULT_LINKS = {
        "channel_username": "MaxExteraPlugins",
        "channel_url": "https://t.me/MaxExteraPlugins",
        "header": {"ru": "MaxExteraPlugins", "en": "MaxExteraPlugins"},
        "buttons": [
            {"title": {"ru": "Канал автора", "en": "Author's Channel"}, "icon": "msg_channel", "url": "https://t.me/MaxExteraPlugins"},
            {"title": {"ru": "Сообщить о баге", "en": "Report a bug"}, "icon": "msg_help", "url": "https://t.me/MaxExteraBot"},
            {"title": {"ru": "Исходный код", "en": "Source code"}, "icon": "msg_link", "url": "https://github.com/MaxExteraPlugins/temp_sub"}
        ]
    }

    _TEXTS = {
        "hint_title": {"ru": "MaxExteraPlugins", "en": "MaxExteraPlugins"},
        "hint_subtitle": {
            "ru": "Вы используете наши плагины — будем рады подписке!",
            "en": "You use our plugins — we'd appreciate your subscription!"
        },
        "settings_channel": {"ru": "Канал автора", "en": "Author's Channel"},
        "settings_bug_report": {"ru": "Сообщить о баге", "en": "Report a bug"}
    }

    @classmethod
    def is_ru(cls) -> bool:
        try:
            from org.telegram.messenger import LocaleController
            lang = str(LocaleController.getInstance().getCurrentLocale().getLanguage() or "").lower()
            return lang in ("ru", "be", "uk", "kk")
        except Exception:
            return False

    @classmethod
    def tr(cls, key: str) -> str:
        entry = cls._TEXTS.get(key, {})
        return entry.get("ru" if cls.is_ru() else "en", entry.get("en", key))

    def __init__(self, plugin, icon_sticker=None):
        self.plugin = plugin
        self.icon_sticker = icon_sticker or getattr(plugin, "__icon__", "MaxExteraPluginsStickers/1")
        self._stopped = False
        self._not_sub_verified = False
        self._recheck_on_resume = False
        self._dialogs_hooks = []

    def _get_global_prefs(self):
        try:
            from org.telegram.messenger import ApplicationLoader
            ctx = ApplicationLoader.applicationContext
            if ctx is not None:
                return ctx.getSharedPreferences(self.GLOBAL_PREFS_NAME, 0)
        except Exception:
            pass
        return None

    def _get_g_bool(self, key: str, default: bool = False) -> bool:
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                return bool(prefs.getBoolean(key, default))
        except Exception:
            pass
        return default

    def _set_g_bool(self, key: str, val: bool):
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                prefs.edit().putBoolean(key, bool(val)).apply()
        except Exception:
            pass

    def _get_g_long(self, key: str, default: int = 0) -> int:
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                return int(prefs.getLong(key, int(default)))
        except Exception:
            pass
        return int(default)

    def _set_g_long(self, key: str, val: int):
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                prefs.edit().putLong(key, int(val)).apply()
        except Exception:
            pass

    def _get_g_str(self, key: str, default=None):
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                return prefs.getString(key, default)
        except Exception:
            pass
        return default

    def _set_g_str(self, key: str, val: str):
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                prefs.edit().putString(key, str(val)).apply()
        except Exception:
            pass

    def _is_globally_dismissed(self) -> bool:
        if self._get_g_bool("sub_card_dismissed", False):
            return True
        try:
            if bool(self.plugin.get_setting("never_show_sub_prompt", False)):
                self._set_g_bool("sub_card_dismissed", True)
                return True
        except Exception:
            pass
        return False

    def _is_globally_subscribed(self) -> bool:
        if self._get_g_bool("sub_was_subscribed", False):
            return True
        try:
            if bool(self.plugin.get_setting("was_subscribed", False)):
                self._set_g_bool("sub_was_subscribed", True)
                return True
        except Exception:
            pass
        return False

    def on_load(self):
        self._stopped = False
        self._not_sub_verified = False
        self._recheck_on_resume = False
        if not self._is_globally_dismissed() and not self._is_globally_subscribed():
            self._ensure_channel_resolved_async()
            self._install_dialogs_hooks()
            self._check_initial_subscription_flow()

    def on_event(self, event_type):
        try:
            if self._stopped or not self._recheck_on_resume:
                return
            if self._is_globally_dismissed() or self._is_globally_subscribed():
                self._recheck_on_resume = False
                self._hide_hint_now()
                return
            name = str(event_type).upper()
            if name.endswith("START") or name.endswith("RESUME"):
                self._recheck_on_resume = False
                def _bg_check():
                    try:
                        if self._stopped:
                            return
                        if self.is_subscribed():
                            self._set_g_bool("sub_was_subscribed", True)
                            try:
                                self.plugin.set_setting("was_subscribed", True)
                            except Exception:
                                pass
                            self._not_sub_verified = False
                            self._hide_hint_now()
                    except Exception:
                        pass
                from client_utils import run_on_queue, EXTERNAL_NETWORK_QUEUE
                run_on_queue(_bg_check, EXTERNAL_NETWORK_QUEUE)
        except Exception:
            pass

    def on_unload(self):
        self._stopped = True
        self._unhook_dialogs()

    def is_allowed(self) -> bool:
        return True

    def _get_links(self) -> dict:
        return self.DEFAULT_LINKS

    def _ensure_channel_resolved_async(self):
        def worker():
            try:
                if self._stopped:
                    return
                cid = self._get_g_long("resolved_channel_id", 0) or int(self.plugin.get_setting("resolved_channel_id", 0) or 0)
                if not cid:
                    links = self._get_links()
                    self._resolve_channel_in_telegram(links.get("channel_username", "MaxExteraPlugins"))
            except Exception:
                pass
        from client_utils import run_on_queue, EXTERNAL_NETWORK_QUEUE
        run_on_queue(worker, EXTERNAL_NETWORK_QUEUE)

    def _open_url(self, url: str, view=None):
        try:
            from org.telegram.messenger.browser import Browser
            from org.telegram.messenger import ApplicationLoader
            from client_utils import get_last_fragment
            ctx = None
            if view is not None:
                ctx = view.getContext()
            if ctx is None:
                frag = get_last_fragment()
                if frag is not None:
                    ctx = frag.getParentActivity()
            if ctx is None:
                ctx = ApplicationLoader.applicationContext
            Browser.openUrl(ctx, url)
        except Exception:
            pass

    def _resolve_channel_in_telegram(self, username: str):
        try:
            from org.telegram.messenger import UserConfig, MessagesController
            from org.telegram.tgnet import ConnectionsManager
            from client_utils import RequestCallback
            from java import jclass as _jclass
            clean_user = str(username or "").lstrip("@")
            if not clean_user:
                return
            acc = int(UserConfig.selectedAccount)
            mc = MessagesController.getInstance(acc)
            if not mc:
                return
            req = None
            for _cls_name in ("org.telegram.tlgen.TLMethod_contacts_resolveUsername", "org.telegram.tgnet.TLRPC$TL_contacts_resolveUsername"):
                try:
                    _c = _jclass(_cls_name)
                    if _c is not None:
                        req = _c()
                        break
                except Exception:
                    pass
            if req is None:
                return
            req.username = clean_user
            helper_ref = self
            def _on_resolved(response, error):
                try:
                    if helper_ref._stopped or error is not None or response is None:
                        return
                    chats = getattr(response, "chats", None)
                    if chats is not None and chats.size() > 0:
                        try:
                            MessagesController.getInstance(acc).putChats(chats, False)
                        except Exception:
                            pass
                        c = chats.get(0)
                        cid = int(getattr(c, "id", 0) or 0)
                        if cid > 0:
                            helper_ref._set_g_long("resolved_channel_id", cid)
                            try:
                                helper_ref.plugin.set_setting("resolved_channel_id", cid)
                            except Exception:
                                pass
                except Exception:
                    pass
            ConnectionsManager.getInstance(acc).sendRequest(req, RequestCallback(_on_resolved, acc))
        except Exception:
            pass

    def is_subscribed(self) -> bool:
        try:
            from org.telegram.messenger import UserConfig, MessagesController, MessagesStorage
            from java.lang import Long as JLong
            links = self._get_links()
            target = str(links.get("channel_username", "MaxExteraPlugins") or "MaxExteraPlugins").lower().lstrip("@")
            saved_cid = self._get_g_long("resolved_channel_id", 0) or int(self.plugin.get_setting("resolved_channel_id", 0) or 0)

            for acc in range(UserConfig.MAX_ACCOUNT_COUNT):
                try:
                    uconf = UserConfig.getInstance(acc)
                    if not uconf.isClientActivated():
                        continue

                    mc = MessagesController.getInstance(acc)
                    storage = MessagesStorage.getInstance(acc)

                    # 1. In-memory check by resolved_channel_id
                    if saved_cid and mc is not None:
                        try:
                            c = mc.getChat(JLong(saved_cid))
                            if c is not None:
                                left = bool(getattr(c, "left", True))
                                kicked = bool(getattr(c, "kicked", False))
                                if not left and not kicked:
                                    return True
                        except Exception:
                            pass

                    # 2. In-memory check by username
                    if mc is not None:
                        try:
                            chat = mc.getUserOrChat(target)
                            if chat is not None:
                                cid = int(getattr(chat, "id", 0) or 0)
                                if cid and not saved_cid:
                                    saved_cid = cid
                                    self._set_g_long("resolved_channel_id", cid)
                                    try:
                                        self.plugin.set_setting("resolved_channel_id", cid)
                                    except Exception:
                                        pass
                                left = bool(getattr(chat, "left", True))
                                kicked = bool(getattr(chat, "kicked", False))
                                if not left and not kicked:
                                    return True
                        except Exception:
                            pass

                    # 3. In-memory dialogs check
                    if mc is not None:
                        try:
                            dialog_lists = []
                            d_chan = getattr(mc, "dialogsChannelsOnly", None)
                            if d_chan is not None and d_chan.size() > 0:
                                dialog_lists.append(d_chan)
                            d_all = mc.getAllDialogs() if hasattr(mc, "getAllDialogs") else getattr(mc, "allDialogs", None)
                            if d_all is not None and d_all.size() > 0:
                                dialog_lists.append(d_all)

                            for d_list in dialog_lists:
                                limit = min(d_list.size(), 300)
                                for i in range(limit):
                                    d = d_list.get(i)
                                    did = getattr(d, "id", 0)
                                    if did < 0:
                                        cid = -did
                                        if saved_cid and cid == saved_cid:
                                            c = mc.getChat(JLong(cid))
                                            if c is not None:
                                                left = bool(getattr(c, "left", True))
                                                kicked = bool(getattr(c, "kicked", False))
                                                if not left and not kicked:
                                                    return True
                                        else:
                                            c = mc.getChat(JLong(cid))
                                            if c is not None:
                                                uname = str(getattr(c, "username", "") or "").lower()
                                                if uname == target:
                                                    if not saved_cid:
                                                        saved_cid = cid
                                                        self._set_g_long("resolved_channel_id", cid)
                                                        try:
                                                            self.plugin.set_setting("resolved_channel_id", cid)
                                                        except Exception:
                                                            pass
                                                    left = bool(getattr(c, "left", True))
                                                    kicked = bool(getattr(c, "kicked", False))
                                                    if not left and not kicked:
                                                        return True
                        except Exception:
                            pass

                    # 4. Storage check (SQLite on disk)
                    if storage is not None and saved_cid:
                        try:
                            if storage.containsLocalDialog(JLong(-saved_cid)):
                                c_sync = storage.getChatSync(JLong(saved_cid))
                                if c_sync is not None:
                                    left = bool(getattr(c_sync, "left", True))
                                    kicked = bool(getattr(c_sync, "kicked", False))
                                    if not left and not kicked:
                                        return True
                                else:
                                    return True
                        except Exception:
                            pass

                        try:
                            db = storage.getDatabase()
                            if db is not None:
                                cur = db.queryFinalized("SELECT did FROM dialogs WHERE did = ?", [JLong(-saved_cid)])
                                if cur is not None:
                                    has_row = bool(cur.next())
                                    cur.dispose()
                                    if has_row:
                                        return True
                        except Exception:
                            pass
                except Exception:
                    pass
        except Exception:
            pass
        return False

    def _build_author_items(self):
        from ui.settings import Header, Text
        links = self._get_links()
        buttons_config = links.get("buttons")

        author_items = []
        if isinstance(buttons_config, list):
            for btn in buttons_config:
                if not isinstance(btn, dict):
                    continue
                raw_url = btn.get("url")
                if isinstance(raw_url, dict):
                    keys = [
                        getattr(self.plugin, "id", None),
                        globals().get("__id__", None),
                        globals().get("__name__", None),
                        self.plugin.__class__.__name__
                    ]
                    keys += [k.lower() for k in keys if isinstance(k, str)]
                    resolved_url = ""
                    for k in keys:
                        if k and k in raw_url:
                            resolved_url = str(raw_url[k] or "").strip()
                            if resolved_url:
                                break
                    url = resolved_url
                elif isinstance(raw_url, str):
                    url = raw_url.strip()
                else:
                    url = ""

                if not url:
                    continue

                title_data = btn.get("title")
                if isinstance(title_data, dict):
                    title = title_data.get("ru" if self.is_ru() else "en") or title_data.get("en") or title_data.get("ru") or ""
                elif isinstance(title_data, str) and title_data:
                    title = title_data
                else:
                    title = btn.get("title_ru" if self.is_ru() else "title_en") or btn.get("title_ru") or btn.get("title_en") or ""

                if not title:
                    continue
                icon = str(btn.get("icon") or "msg_channel").strip()

                def make_click(u):
                    return lambda v=None: self._open_url(u, v)

                author_items.append(Text(text=title, icon=icon, on_click=make_click(url)))
        else:
            for k, text_key, icon_name in [
                ("channel_url", "settings_channel", "msg_channel"),
                ("bug_report_url", "settings_bug_report", "msg_help")
            ]:
                u = str(links.get(k) or "").strip()
                if u:
                    author_items.append(Text(text=self.tr(text_key), icon=icon_name, on_click=lambda v=None, target_u=u: self._open_url(target_u, v)))

        hdr = links.get("header") or "MaxExteraPlugins"
        if isinstance(hdr, dict):
            hdr_text = hdr.get("ru" if self.is_ru() else "en") or hdr.get("ru") or hdr.get("en") or "MaxExteraPlugins"
        else:
            hdr_text = str(hdr)
        return hdr_text, author_items

    def append_settings(self, original_items=None) -> list:
        from ui.settings import Header, Divider

        if original_items and any(getattr(x, "text", "") == "MaxExteraPlugins" for x in original_items if type(x).__name__ == "Header"):
            return original_items

        hdr_text, author_items = self._build_author_items()
        res = list(original_items) if original_items else []
        if author_items:
            if res and type(res[-1]).__name__ != "Divider":
                res.append(Divider())
            res.append(Header(text=hdr_text))
            res.extend(author_items)
        return res

    def prepend_settings(self, original_items=None) -> list:
        return self.append_settings(original_items)

    def _is_main_dialogs_screen(self, fragment) -> bool:
        try:
            if fragment is None:
                return False
            if str(fragment.getClass().getName()) != "org.telegram.ui.DialogsActivity":
                return False
            from hook_utils import get_private_field
            try:
                fid = get_private_field(fragment, "folderId")
                if fid is not None and int(fid) != 0:
                    return False
            except Exception:
                pass
            try:
                only_sel = get_private_field(fragment, "onlySelect")
                if bool(only_sel):
                    return False
            except Exception:
                pass
            return True
        except Exception:
            return False

    def _get_current_dialogs_fragment(self):
        try:
            from java import jclass
            LaunchActivity = jclass("org.telegram.ui.LaunchActivity")
            if hasattr(LaunchActivity, "getLastFragmentIncludeMainTabs"):
                f = LaunchActivity.getLastFragmentIncludeMainTabs()
                if f is not None and self._is_main_dialogs_screen(f):
                    return f
        except Exception:
            pass
        try:
            from client_utils import get_last_fragment
            f = get_last_fragment()
            if f is not None and self._is_main_dialogs_screen(f):
                return f
        except Exception:
            pass
        return None

    def _install_dialogs_hooks(self):
        if self._dialogs_hooks:
            return
        try:
            from hook_utils import find_class
            from base_plugin import MethodHook
            hook_all = getattr(self.plugin, "hook_all_methods", None)
            if hook_all is None:
                return
            dialogs_clazz = find_class("org.telegram.ui.DialogsActivity")
            if dialogs_clazz is None:
                return
            helper_ref = self

            class _MepDialogsHook(MethodHook):
                def after_hooked_method(self, param):
                    try:
                        if helper_ref._stopped or not helper_ref._not_sub_verified:
                            return
                        if helper_ref._is_globally_dismissed() or helper_ref._is_globally_subscribed():
                            helper_ref._hide_hint_on_fragment(param.thisObject)
                            return
                        helper_ref._show_hint_on_fragment(param.thisObject)
                    except Exception:
                        pass

            h_cls = _MepDialogsHook()
            for mname in ("onResume", "onBecomeFullyVisible"):
                try:
                    uh = hook_all(dialogs_clazz, mname, h_cls)
                    if uh is not None:
                        if isinstance(uh, (list, tuple, set)):
                            self._dialogs_hooks.extend([h for h in uh if h is not None])
                        else:
                            self._dialogs_hooks.append(uh)
                except Exception:
                    pass
        except Exception:
            pass

    def _unhook_dialogs(self):
        unhook = getattr(self.plugin, "unhook_method", None)
        if unhook is not None:
            for h in self._dialogs_hooks:
                try:
                    unhook(h)
                except Exception:
                    pass
        self._dialogs_hooks = []

    def _dismiss_hint_forever(self, top_panel, cell):
        self._set_g_bool("sub_card_dismissed", True)
        self._not_sub_verified = False
        self._recheck_on_resume = False
        self._unhook_dialogs()
        try:
            from android.view import View
            if top_panel is not None and cell is not None:
                if hasattr(top_panel, "setViewVisible"):
                    top_panel.setViewVisible(cell, False)
                else:
                    cell.setVisibility(View.GONE)
        except Exception:
            pass

    def _hide_hint_on_fragment(self, fragment):
        try:
            if fragment is None:
                return
            from hook_utils import get_private_field
            from android.view import View
            top_panel = get_private_field(fragment, "topPanelLayout")
            if top_panel is None:
                return
            cell = top_panel.findViewWithTag(self.HINT_TAG)
            if cell is not None:
                if hasattr(top_panel, "setViewVisible"):
                    top_panel.setViewVisible(cell, False)
                else:
                    cell.setVisibility(View.GONE)
        except Exception:
            pass

    def _hide_hint_now(self):
        def _ui():
            try:
                self._hide_hint_on_fragment(self._get_current_dialogs_fragment())
            except Exception:
                pass
        try:
            from android_utils import run_on_ui_thread
            run_on_ui_thread(_ui)
        except Exception:
            pass

    def _show_hint_on_fragment(self, fragment):
        try:
            if self._stopped or not self._is_main_dialogs_screen(fragment):
                return
            if self._is_globally_dismissed() or self._is_globally_subscribed():
                self._hide_hint_on_fragment(fragment)
                return
            from hook_utils import get_private_field
            from android.view import View
            top_panel = get_private_field(fragment, "topPanelLayout")
            if top_panel is None:
                return

            cell = None
            try:
                cell = top_panel.findViewWithTag(self.HINT_TAG)
            except Exception:
                cell = None

            if cell is not None:
                try:
                    if cell.getVisibility() == View.VISIBLE:
                        return
                except Exception:
                    pass

            if cell is None:
                from hook_utils import find_class
                from android_utils import OnClickListener
                hint_cls = find_class("org.telegram.ui.Cells.DialogsHintCell")
                if hint_cls is None:
                    return
                ctx = top_panel.getContext()
                if ctx is None:
                    return
                cell = hint_cls(ctx)
                try:
                    cell.setTag(self.HINT_TAG)
                except Exception:
                    pass
                try:
                    from org.telegram.ui.ActionBar import Theme
                    cell.setBackground(Theme.getSelectorDrawable(False))
                except Exception:
                    pass
                top_panel.addView(cell)

            title = self.tr("hint_title")
            sub = self.tr("hint_subtitle")
            try:
                cell.setText(title, sub, False, False)
            except Exception:
                try:
                    cell.setText(title, sub)
                except Exception:
                    pass

            from android_utils import OnClickListener
            links = self._get_links()
            url = str(links.get("channel_url") or "https://t.me/MaxExteraPlugins")

            def _on_click(v):
                self._recheck_on_resume = True
                self._open_url(url, v)

            def _on_close(v):
                self._dismiss_hint_forever(top_panel, cell)

            cell.setOnClickListener(OnClickListener(_on_click))
            try:
                cell.setOnCloseListener(OnClickListener(_on_close))
            except Exception:
                pass
            try:
                cell.updateColors()
            except Exception:
                pass
            try:
                if hasattr(top_panel, "setViewVisible"):
                    top_panel.setViewVisible(cell, True)
                else:
                    cell.setVisibility(View.VISIBLE)
            except Exception:
                pass
        except Exception:
            pass

    def _check_initial_subscription_flow(self):
        def flow():
            try:
                if self._stopped or self._is_globally_dismissed() or self._is_globally_subscribed():
                    return
                if self.is_subscribed():
                    self._set_g_bool("sub_was_subscribed", True)
                    try:
                        self.plugin.set_setting("was_subscribed", True)
                    except Exception:
                        pass
                    self._unhook_dialogs()
                    return
                if self._stopped or self._is_globally_dismissed():
                    return
                self._not_sub_verified = True
                def _ui():
                    try:
                        if self._stopped or self._is_globally_dismissed() or self._is_globally_subscribed():
                            return
                        frag = self._get_current_dialogs_fragment()
                        if frag is not None:
                            self._show_hint_on_fragment(frag)
                    except Exception:
                        pass
                from android_utils import run_on_ui_thread
                run_on_ui_thread(_ui)
            except Exception:
                pass
        from client_utils import run_on_queue, EXTERNAL_NETWORK_QUEUE
        run_on_queue(flow, EXTERNAL_NETWORK_QUEUE, 1500)



class TempSubPlugin(BasePlugin):

    def on_plugin_load(self):
        self._unloaded = False
        self._author_helper = AuthorChannelHelper(self, icon_sticker=globals().get("__icon__", "MaxExteraPluginsStickers/1"))
        self._author_helper.on_load()
        self._ensure_data()
        self._setup_join_button_hook()
        self._setup_drawer_menu()

        def _bg_load():
            if getattr(self, "_unloaded", False):
                return
            self._sync_dex_state()

        threading.Thread(target=_bg_load, daemon=True, name="TempSub-init").start()
        run_on_queue(self._check_and_leave_expired, PLUGINS_QUEUE, 5000)
        self._schedule_periodic_check()

    def on_plugin_unload(self):
        self._unloaded = True
        if hasattr(self, "_author_helper"):
            self._author_helper.on_unload()
        global _check_task_scheduled, _button_refs, _inline_states, _attached_click_ids, _leaving_channel_ids, _dex_bridge
        _check_task_scheduled = False
        _button_refs.clear()
        _inline_states.clear()
        _attached_click_ids.clear()
        _leaving_channel_ids.clear()
        for h in getattr(self, "_hook_handles", []):
            try:
                self.unhook_method(h)
            except Exception:
                pass
        self._hook_handles = []
        try:
            self.remove_menu_item("tempsub_drawer")
        except Exception:
            pass
        try:
            if _dex_bridge is not None:
                _dex_bridge.unload()
                _dex_bridge = None
        except Exception:
            pass

    def _sync_dex_state(self):
        try:
            dex = _get_dex()
            if dex.ensure_loaded():
                dex.call("pySetBadgeEnabled", bool(self.get_setting("chat_list_badge", True)))
                dex.call("pySyncSubs", json.dumps(self._get_subs()))
        except Exception:
            pass

    def on_app_event(self, event: AppEvent):
        if hasattr(self, "_author_helper"):
            self._author_helper.on_event(event)
        if event == AppEvent.START or event == AppEvent.RESUME:
            run_on_queue(self._check_and_leave_expired, PLUGINS_QUEUE, 2000)
            self._schedule_periodic_check()

    # ---------------------------------------------------------------
    # Button on the Join bar
    # ---------------------------------------------------------------

    def _setup_join_button_hook(self):
        try:
            ChatActivityClass = find_class("org.telegram.ui.ChatActivity")
            if not ChatActivityClass:
                return

            me = self

            class BottomOverlayHook(MethodHook):
                def after_hooked_method(self_hook, param):
                    try:
                        chat_activity = param.thisObject
                        if chat_activity is None:
                            return
                        run_on_ui_thread(lambda: me._try_attach_button(chat_activity), 0)
                        run_on_ui_thread(lambda: me._try_attach_button(chat_activity), 150)
                    except:
                        pass

            self._hook_handles = []
            try:
                hs = self.hook_all_methods(ChatActivityClass, "updateBottomOverlay", BottomOverlayHook())
                if hs:
                    self._hook_handles.extend(hs)
            except:
                pass

            try:
                hs = self.hook_all_methods(ChatActivityClass, "onResume", BottomOverlayHook())
                if hs:
                    self._hook_handles.extend(hs)
            except:
                pass

        except Exception:
            _log_err(self, "temp_sub: hook setup error")

    def _get_join_container(self, chat_activity):
        try:
            bcbl = get_private_field(chat_activity, "bottomChannelButtonsLayout")
            if bcbl is not None:
                try:
                    container = bcbl.getContainer()
                    if container is not None:
                        return container
                except:
                    pass
        except:
            pass
        try:
            return get_private_field(chat_activity, "bottomOverlayChat")
        except:
            return None

    def _get_join_bar(self, chat_activity):
        try:
            return get_private_field(chat_activity, "bottomOverlayChatText")
        except:
            return None

    def _find_attached_button(self, container):
        try:
            count = container.getChildCount()
            for i in range(count):
                child = container.getChildAt(i)
                if child is not None:
                    try:
                        if BUTTON_TAG == child.getTag():
                            return child
                    except:
                        pass
        except:
            pass
        return None

    def _create_button(self, container):
        try:
            from android.widget import FrameLayout, ImageView
            from android.view import View
            from android.graphics import PorterDuff, PorterDuffColorFilter
            from org.telegram.ui.ActionBar import Theme
            from org.telegram.ui.Components import LayoutHelper, ScaleStateListAnimator
            from java import jclass

            try:
                activity = container.getContext()
            except:
                activity = _activity()
            if activity is None:
                return None

            accent = Theme.getColor(Theme.key_featuredStickers_addButton)
            text_color = Theme.getColor(Theme.key_featuredStickers_buttonText)
            ripple_color = (int(text_color) & 0x00FFFFFF) | 0x33000000

            btn = FrameLayout(activity)
            btn.setTag(BUTTON_TAG)
            btn.setContentDescription("Временная подписка")
            btn.setClickable(True)
            btn.setFocusable(True)

            dp = AndroidUtilities.dp
            bg_norm = Theme.createRoundRectDrawable(dp(4), dp(21), dp(21), dp(4), int(accent))
            bg_press = Theme.createRoundRectDrawable(dp(21), dp(21), dp(21), dp(21), int(accent))
            btn.setBackground(bg_norm)

            ripple_view = View(activity)
            try:
                rip_norm = Theme.createRadSelectorDrawable(int(ripple_color), 4, 21, 21, 4)
                rip_press = Theme.createRadSelectorDrawable(int(ripple_color), 21, 21, 21, 21)
                if rip_norm:
                    ripple_view.setBackground(rip_norm)
            except Exception:
                rip_norm = None
                rip_press = None
            btn.addView(ripple_view, LayoutHelper.createFrame(-1, -1))

            icon_view = ImageView(activity)
            icon_view.setScaleType(ImageView.ScaleType.CENTER)
            try:
                icon_cls = jclass("org.telegram.messenger.R$drawable")
                icon_id = getattr(icon_cls, "msg_calendar2", 0)
            except Exception:
                icon_id = 0
            if icon_id:
                try:
                    icon_view.setImageResource(icon_id)
                    icon_view.setColorFilter(PorterDuffColorFilter(int(text_color), PorterDuff.Mode.SRC_IN))
                except Exception:
                    pass
            btn.addView(icon_view, LayoutHelper.createFrame(-1, -1, 17))

            try:
                ScaleStateListAnimator.apply(btn, 0.05, 1.2)
            except Exception:
                pass

            try:
                from java import dynamic_proxy
                OnTouchInterface = find_class("android.view.View$OnTouchListener")
                if OnTouchInterface is not None:
                    pressed_state = [False]

                    class SplitTouchListener(dynamic_proxy(OnTouchInterface)):
                        def onTouch(self_t, v, event):
                            try:
                                action = event.getAction() & 0xFF
                                if action == 0 and not pressed_state[0]:
                                    pressed_state[0] = True
                                    btn.setBackground(bg_press)
                                    if rip_press:
                                        ripple_view.setBackground(rip_press)
                                elif action in (1, 3) and pressed_state[0]:
                                    pressed_state[0] = False
                                    btn.setBackground(bg_norm)
                                    if rip_norm:
                                        ripple_view.setBackground(rip_norm)
                            except Exception:
                                pass
                            return False

                    btn.setOnTouchListener(SplitTouchListener())
            except Exception:
                pass

            lp = LayoutHelper.createFrame(42, 42, 21, 0, 3, 3, 3)
            container.addView(btn, lp)
            return btn
        except Exception:
            _log_err(self, "temp_sub: create button error")
            return None

    def _style_left_join_bar(self, bar, split_active):
        if bar is None:
            return
        try:
            from org.telegram.ui.ActionBar import Theme
            from org.telegram.ui.Components import ScaleStateListAnimator
            dp = AndroidUtilities.dp
            lp = bar.getLayoutParams()
            if split_active:
                accent = Theme.getColor(Theme.key_featuredStickers_addButton)
                bar.setBackground(Theme.createRoundRectDrawable(dp(21), dp(4), dp(4), dp(21), int(accent)))
                try:
                    ScaleStateListAnimator.apply(bar, 0.02, 1.2)
                except Exception:
                    pass
                if lp is not None:
                    changed = (
                        lp.height != dp(42)
                        or getattr(lp, "rightMargin", 0) != dp(48)
                        or getattr(lp, "leftMargin", 0) != dp(3)
                    )
                    if changed:
                        lp.width = -1
                        lp.height = dp(42)
                        if hasattr(lp, "gravity"):
                            lp.gravity = 16
                        lp.leftMargin = dp(3)
                        lp.topMargin = dp(3)
                        lp.rightMargin = dp(48)
                        lp.bottomMargin = dp(3)
                        bar.setLayoutParams(lp)
                bar.setTag(0x7F0A0001, SPLIT_APPLIED_TAG)
            else:
                if bar.getTag(0x7F0A0001) == SPLIT_APPLIED_TAG:
                    bar.setBackground(None)
                    if lp is not None:
                        lp.width = -1
                        lp.height = -1
                        if hasattr(lp, "gravity"):
                            lp.gravity = 0
                        lp.leftMargin = 0
                        lp.topMargin = 0
                        lp.rightMargin = 0
                        lp.bottomMargin = 0
                        bar.setLayoutParams(lp)
                    bar.setTag(0x7F0A0001, None)
        except Exception:
            pass

    def _bar_text_width(self, bar):
        # UnreadCounterTextView keeps a fixed-width StaticLayout: its width is
        # the real text width and never adapts when we shrink the view.
        try:
            layout = get_private_field(bar, "textLayout")
            if layout is not None:
                return int(layout.getWidth())
        except Exception:
            pass
        return None

    def _split_fits(self, container, bar):
        # Split mode reserves 48dp (chip) + 3dp left margin of the row;
        # steal that width only if the text still has ~20dp of breathing room,
        # otherwise switch to the inline icon so nothing gets squeezed out.
        try:
            cw = container.getMeasuredWidth()
            tw = self._bar_text_width(bar)
            if cw > 0 and tw is not None:
                return tw + AndroidUtilities.dp(20) <= cw - AndroidUtilities.dp(51)
        except Exception:
            pass
        return True

    def _apply_inline_icon(self, bar):
        try:
            last_text = get_private_field(bar, "lastText")
            if last_text is None or len(str(last_text)) == 0:
                return
            key = id(bar)
            text_s = str(last_text)
            if _inline_states.get(key) == ("icon", text_s):
                return
            from java import jclass
            try:
                icon_id = getattr(jclass("org.telegram.messenger.R$drawable"), "msg_calendar2", 0)
            except Exception:
                icon_id = 0
            if not icon_id:
                return
            drawable = bar.getContext().getResources().getDrawable(icon_id).mutate()
            try:
                color_key = get_private_field(bar, "textColorKey")
            except Exception:
                color_key = None
            from org.telegram.ui.ActionBar import Theme
            try:
                color = Theme.getColor(int(color_key or Theme.key_chat_fieldOverlayText))
            except Exception:
                color = Theme.getColor(Theme.key_chat_fieldOverlayText)
            from android.graphics import PorterDuff, PorterDuffColorFilter
            drawable.setColorFilter(PorterDuffColorFilter(int(color), PorterDuff.Mode.SRC_IN))
            # host early-returns on reference-equal text; a fresh instance
            # forces it to rebuild the layout with our icon prepended
            bar.setTextInfo(drawable, str(text_s))
            _inline_states[key] = ("icon", text_s)
            if len(_inline_states) > 32:
                _inline_states.clear()
        except Exception:
            pass

    def _inline_clear(self, bar):
        try:
            if _inline_states.pop(id(bar), None) is None:
                return
            last_text = get_private_field(bar, "lastText")
            if last_text is not None:
                bar.setText(str(last_text))
        except Exception:
            pass

    def _is_ios_panel(self, container):
        try:
            bg = container.getBackground()
            if bg is not None and "ios_input_panel" in str(bg.getClass().getName()):
                return True
        except Exception:
            pass
        return False

    def _find_ios_button(self, bcbl):
        try:
            count = bcbl.getChildCount()
            for i in range(count):
                child = bcbl.getChildAt(i)
                if child is not None and BUTTON_IOS_TAG == child.getTag():
                    return child
        except Exception:
            pass
        return None

    def _create_ios_button(self, bcbl):
        try:
            from android.widget import FrameLayout, ImageView
            from android.view import View
            from android.graphics import PorterDuff, PorterDuffColorFilter
            from org.telegram.ui.ActionBar import Theme
            from org.telegram.ui.Components import LayoutHelper, ScaleStateListAnimator
            from java import jclass

            activity = bcbl.getContext() or _activity()
            if activity is None:
                return None

            accent = Theme.getColor(Theme.key_featuredStickers_addButton)
            text_color = Theme.getColor(Theme.key_featuredStickers_buttonText)
            ripple_color = (int(text_color) & 0x00FFFFFF) | 0x33000000

            btn = FrameLayout(activity)
            btn.setTag(BUTTON_IOS_TAG)
            btn.setContentDescription("Временная подписка")
            btn.setClickable(True)
            btn.setFocusable(True)

            dp = AndroidUtilities.dp
            btn.setBackground(Theme.createRoundRectDrawable(dp(20), int(accent)))

            ripple_view = View(activity)
            try:
                rip = Theme.createRadSelectorDrawable(int(ripple_color), 20, 20, 20, 20)
                if rip:
                    ripple_view.setBackground(rip)
            except Exception:
                pass
            btn.addView(ripple_view, LayoutHelper.createFrame(-1, -1))

            icon_view = ImageView(activity)
            icon_view.setScaleType(ImageView.ScaleType.CENTER)
            try:
                icon_id = getattr(jclass("org.telegram.messenger.R$drawable"), "msg_calendar2", 0)
            except Exception:
                icon_id = 0
            if icon_id:
                try:
                    icon_view.setImageResource(icon_id)
                    icon_view.setColorFilter(PorterDuffColorFilter(int(text_color), PorterDuff.Mode.SRC_IN))
                except Exception:
                    pass
            btn.addView(icon_view, LayoutHelper.createFrame(-1, -1, 17))

            try:
                ScaleStateListAnimator.apply(btn, 0.05, 1.2)
            except Exception:
                pass

            bcbl.addView(btn, LayoutHelper.createFrame(40, 40, 51))
            return btn
        except Exception:
            _log_err(self, "temp_sub: create ios button error")
            return None

    def _position_ios_button(self, bcbl, container, ios_btn):
        try:
            if ios_btn is None or ios_btn.getVisibility() == 8:
                return
            dp = AndroidUtilities.dp
            cw = container.getWidth()
            ch = container.getHeight()
            if cw <= 0 or ch <= 0:
                return
            cleft = container.getLeft()
            ctop = container.getTop()
            shift = dp(23)
            if cleft - shift < dp(12):
                shift = max(0, cleft - dp(12))
            container.setTranslationX(float(-shift))
            btn_x = float(cleft - shift + cw + dp(6))
            btn_y = float(ctop + (ch - dp(40)) / 2.0)
            ios_btn.setTranslationX(btn_x)
            ios_btn.setTranslationY(btn_y)
        except Exception:
            pass

    def _ensure_ios_layout_listener(self, bcbl, container):
        try:
            if container.getTag(0x7F0A0002) == "tempsub_ios_lc":
                return
            from java import dynamic_proxy
            OnLayoutChange = find_class("android.view.View$OnLayoutChangeListener")
            if OnLayoutChange is None:
                return
            me = self

            class ContainerLayoutListener(dynamic_proxy(OnLayoutChange)):
                def onLayoutChange(self_l, v, l, t, r, b, ol, ot, or_, ob):
                    try:
                        ios_btn = me._find_ios_button(bcbl)
                        if ios_btn is not None and ios_btn.getVisibility() != 8:
                            me._position_ios_button(bcbl, container, ios_btn)
                    except Exception:
                        pass

            container.addOnLayoutChangeListener(ContainerLayoutListener())
            container.setTag(0x7F0A0002, "tempsub_ios_lc")
        except Exception:
            pass

    def _try_attach_button(self, chat_activity):
        try:
            current_chat = get_private_field(chat_activity, "currentChat")
            if current_chat is None:
                return

            try:
                not_in_chat = ChatObject.isNotInChat(current_chat)
            except:
                not_in_chat = False

            container = self._get_join_container(chat_activity)
            if container is None:
                return

            bcbl = None
            try:
                bcbl = get_private_field(chat_activity, "bottomChannelButtonsLayout")
            except Exception:
                pass

            bar = self._get_join_bar(chat_activity)
            visible = not_in_chat
            if visible and bar is not None:
                try:
                    if bar.getVisibility() != 0:
                        visible = False
                except:
                    pass

            if visible and bcbl is not None and self._is_ios_panel(container):
                old_btn = self._find_attached_button(container)
                if old_btn is not None:
                    try:
                        old_btn.setVisibility(8)
                    except Exception:
                        pass
                self._inline_clear(bar)
                self._style_left_join_bar(bar, False)

                ios_btn = self._find_ios_button(bcbl)
                if ios_btn is None:
                    ios_btn = self._create_ios_button(bcbl)
                if ios_btn is not None:
                    try:
                        ios_btn.setVisibility(0 if container.getVisibility() == 0 else 4)
                    except Exception:
                        ios_btn.setVisibility(0)
                    if not self._button_has_click(ios_btn):
                        self._attach_click(ios_btn, chat_activity)
                    self._ensure_ios_layout_listener(bcbl, container)
                    self._position_ios_button(bcbl, container, ios_btn)
                return

            try:
                if container.getTranslationX() != 0.0:
                    container.setTranslationX(0.0)
            except Exception:
                pass
            if bcbl is not None:
                ios_btn = self._find_ios_button(bcbl)
                if ios_btn is not None:
                    try:
                        ios_btn.setVisibility(8)
                    except Exception:
                        pass

            button = self._find_attached_button(container)
            if button is None:
                if not not_in_chat:
                    return
                button = self._create_button(container)
            if button is None:
                return

            if visible:
                if bcbl is not None and not self._split_fits(container, bar):
                    # Узкий бабл: у текста нет запаса — не отнимаем ширину у
                    # полосы, а рисуем календарь слева от текста внутри неё
                    # (нативный паттерн хоста setTextInfo(Drawable, ...)).
                    try:
                        button.setVisibility(8)
                    except:
                        pass
                    self._style_left_join_bar(bar, False)
                    self._apply_inline_icon(bar)
                else:
                    try:
                        if bcbl is not None:
                            bcbl.setCenterAccentBackground(False, False)
                    except Exception:
                        pass
                    self._inline_clear(bar)
                    self._style_left_join_bar(bar, True)
                    try:
                        if container.getVisibility() == 0:
                            button.setVisibility(0)
                        else:
                            button.setVisibility(4)
                    except:
                        button.setVisibility(0)
            else:
                _inline_states.pop(id(bar), None)
                self._style_left_join_bar(bar, False)
                try:
                    button.setVisibility(8)
                except:
                    pass

            if not self._button_has_click(button):
                self._attach_click(button, chat_activity)
        except Exception:
            _log_err(self, "temp_sub: attach button error")

    def _button_has_click(self, button):
        try:
            from java.lang import System as JSystem
            return int(JSystem.identityHashCode(button)) in _attached_click_ids
        except:
            return False

    def _attach_click(self, button, chat_activity):
        me = self
        chat_ref = chat_activity

        def on_click(view):
            try:
                _m3_haptic(view)
                chat = get_private_field(chat_ref, "currentChat")
                if chat is None:
                    return
                try:
                    if not ChatObject.isNotInChat(chat):
                        return
                except:
                    return
                channel_id = chat.id
                access_hash = chat.access_hash
                title = chat.title
                username = ""
                try:
                    if chat.username:
                        username = chat.username
                except:
                    pass
                run_on_ui_thread(lambda: me._show_quick_temp_sub_dialog(
                    channel_id, access_hash, title, username
                ))
            except:
                pass

        def on_long_click(view):
            try:
                on_click(view)
                return True
            except:
                return False

        try:
            button.setOnClickListener(OnClickListener(on_click))
            button.setOnLongClickListener(OnLongClickListener(on_long_click))
        except:
            pass

        try:
            from java.lang import System as JSystem
            _attached_click_ids.add(int(JSystem.identityHashCode(button)))
        except:
            pass

    # ---------------------------------------------------------------
    # Quick dialog (from the button / long press)
    # ---------------------------------------------------------------

    PRESET_DAYS = [1, 2, 3, 7, 14, 30, 90]

    def _create_presets_row(self, activity, input_date, pal=None):
        try:
            from android.widget import HorizontalScrollView, LinearLayout, TextView

            if pal is None:
                pal = _M3Palette.resolve(activity)
            dp = AndroidUtilities.dp
            ru = AuthorChannelHelper.is_ru()

            scroll = HorizontalScrollView(activity)
            scroll.setHorizontalScrollBarEnabled(False)
            scroll.setClipToPadding(False)
            scroll.setPadding(0, dp(6), 0, dp(10))

            row = LinearLayout(activity)
            row.setOrientation(LinearLayout.HORIZONTAL)
            row.setGravity(16)
            scroll.addView(row)

            buttons = []
            sel_ripple = _m3_with_alpha(pal.on_primary, 0x33)
            norm_ripple = _m3_with_alpha(pal.on_surface, 0x1A)

            def style_btn(btn, selected):
                if selected:
                    btn.setBackground(_m3_ripple(pal.primary, sel_ripple, 999, 999, 0))
                    btn.setTextColor(pal.on_primary)
                else:
                    btn.setBackground(_m3_ripple(pal.surface_container_high, norm_ripple, 999, 999, pal.outline_variant))
                    btn.setTextColor(pal.on_surface_variant)

            for days in self.PRESET_DAYS:
                btn = TextView(activity)
                btn.setText(f"{days}д" if ru else f"{days}d")
                btn.setAllCaps(False)
                btn.setTextSize(13.0)
                btn.setTypeface(AndroidUtilities.bold())
                btn.setGravity(17)
                btn.setClickable(True)
                btn.setFocusable(True)
                btn.setPadding(dp(14), dp(8), dp(14), dp(8))
                style_btn(btn, False)

                lp = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                )
                lp.rightMargin = dp(8)
                row.addView(btn, lp)
                buttons.append(btn)

                def make_handler(d, b):
                    def handler(v):
                        _m3_haptic(v)
                        dt = datetime.datetime.now() + datetime.timedelta(days=d)
                        input_date.setText(dt.strftime("%Y-%m-%d %H:%M"))
                        for other in buttons:
                            style_btn(other, False)
                        style_btn(b, True)
                    return handler

                btn.setOnClickListener(OnClickListener(make_handler(days, btn)))

            return scroll, buttons
        except Exception:
            _log_err(self, "temp_sub: presets row error")
            return None, []

    def _preselect_preset(self, buttons, days):
        try:
            for i, d in enumerate(self.PRESET_DAYS):
                if d == days:
                    buttons[i].performClick()
                    return
        except:
            pass

    def _show_quick_temp_sub_dialog(self, channel_id, access_hash, title, username):
        a = _activity()
        if not a:
            BulletinHelper.show_error("Не удалось получить активность.")
            return

        dex = _get_dex()
        if dex.ensure_loaded():
            try:
                from java import dynamic_proxy
                Runnable = find_class("java.lang.Runnable")
                me = self
                ch_id = channel_id
                acc_hash = access_hash
                ch_title = title
                ch_username = username or ""
                display_title = ch_title or (f"@{ch_username}" if ch_username else "Канал")

                class ConfirmRunnable(dynamic_proxy(Runnable)):
                    def run(self_r):
                        try:
                            if not bool(dex.get_field("lastResultConfirmed", False)):
                                return
                            leave_ts = int(dex.get_field("lastResultLeaveAt", 0))
                            do_archive = bool(dex.get_field("lastResultArchive", True))
                            if leave_ts > int(time.time()):
                                run_on_queue(
                                    lambda: me._join_channel(ch_id, acc_hash, ch_title, ch_username, leave_ts, do_archive),
                                    PLUGINS_QUEUE
                                )
                        except Exception:
                            _log_err(me, "temp_sub: schedule sheet confirm error")

                default_archive = bool(self.get_setting("auto_archive", True))
                dex.call("pyShowScheduleSheet", a, display_title, 0, default_archive, False, ConfirmRunnable())
                return
            except Exception:
                _log_err(self, "temp_sub: native schedule sheet error")

        try:
            from android.widget import FrameLayout, LinearLayout, TextView
            from android.view import View, Gravity
            from org.telegram.ui.ActionBar import BottomSheet

            dp = AndroidUtilities.dp
            pal = _M3Palette.resolve(a)
            nav_bottom = _m3_nav_bottom()

            sheet = BottomSheet(a, False)
            sheet.setApplyBottomPadding(False)
            try:
                sheet.setBackgroundColor(pal.surface_container_low)
            except Exception:
                pass
            try:
                sheet.fixNavigationBar(pal.surface_container_low)
            except Exception:
                pass

            lay = LinearLayout(a)
            lay.setOrientation(LinearLayout.VERTICAL)
            lay.setBackground(_m3_shape(pal.surface_container_low, 28, 0, 0))
            lay.setElevation(0.0)
            lay.setPadding(dp(20), dp(10), dp(20), dp(20) + nav_bottom)

            handle = View(a)
            handle.setBackground(_m3_shape(_m3_with_alpha(pal.outline, 0x66), 999, 999, 0))
            h_lp = LinearLayout.LayoutParams(dp(36), dp(4))
            h_lp.gravity = Gravity.CENTER_HORIZONTAL
            h_lp.bottomMargin = dp(12)
            lay.addView(handle, h_lp)

            title_tv = TextView(a)
            title_tv.setText("Временная подписка")
            title_tv.setTextColor(pal.on_surface)
            title_tv.setTextSize(22.0)
            title_tv.setTypeface(AndroidUtilities.bold())
            lay.addView(title_tv)

            info_tv = TextView(a)
            info_tv.setText(str(title or "Канал"))
            info_tv.setTextColor(pal.on_surface_variant)
            info_tv.setTextSize(14.0)
            info_tv.setPadding(0, dp(3), 0, dp(12))
            lay.addView(info_tv)

            lbl = TextView(a)
            lbl.setText("Дата отписки")
            lbl.setTextColor(pal.on_surface_variant)
            lbl.setTextSize(13.0)
            lbl.setTypeface(AndroidUtilities.bold())
            lay.addView(lbl)

            input_date = _m3_make_input(a, pal, "ГГГГ-ММ-ДД ЧЧ:ММ")
            default_dt = datetime.datetime.now() + datetime.timedelta(days=7)
            input_date.setText(default_dt.strftime("%Y-%m-%d %H:%M"))

            presets_row, preset_buttons = self._create_presets_row(a, input_date, pal)
            if presets_row is not None:
                lay.addView(presets_row)

            lay.addView(input_date)
            self._preselect_preset(preset_buttons, 7)

            hint_tv = TextView(a)
            hint_tv.setText("Пример: 2025-12-31 или 2025-12-31 18:00")
            hint_tv.setTextColor(pal.on_surface_variant)
            hint_tv.setTextSize(12.0)
            hint_tv.setPadding(dp(4), dp(6), 0, dp(12))
            lay.addView(hint_tv)

            archive_checked = [bool(self.get_setting("auto_archive", True))]
            arc_row = LinearLayout(a)
            arc_row.setOrientation(LinearLayout.HORIZONTAL)
            arc_row.setGravity(Gravity.CENTER_VERTICAL)
            arc_row.setBackground(_m3_ripple(pal.surface_container_high, _m3_with_alpha(pal.on_surface, 0x1A), 20, 20, 0))
            arc_row.setElevation(0.0)
            arc_row.setPadding(dp(16), dp(12), dp(14), dp(12))
            arc_row.setClickable(True)
            arc_row.setFocusable(True)

            arc_tv = TextView(a)
            arc_tv.setText("Отправить в архив")
            arc_tv.setTextColor(pal.on_surface)
            arc_tv.setTextSize(15.0)
            arc_tv.setTypeface(AndroidUtilities.bold())
            arc_row.addView(arc_tv, LinearLayout.LayoutParams(0, -2, 1.0))

            switch_slot = FrameLayout(a)
            switch_slot.addView(_m3_switch_view(a, pal, archive_checked[0]))
            arc_row.addView(switch_slot, LinearLayout.LayoutParams(-2, -2))

            def on_toggle_arc(v):
                _m3_haptic(v)
                archive_checked[0] = not archive_checked[0]
                switch_slot.removeAllViews()
                switch_slot.addView(_m3_switch_view(a, pal, archive_checked[0]))

            arc_row.setOnClickListener(OnClickListener(on_toggle_arc))
            arc_lp = LinearLayout.LayoutParams(-1, -2)
            arc_lp.bottomMargin = dp(14)
            lay.addView(arc_row, arc_lp)

            me = self
            ch_id = channel_id
            acc_hash = access_hash
            ch_title = title
            ch_username = username

            btn_save = TextView(a)
            btn_save.setText("Подписаться")
            btn_save.setAllCaps(False)
            btn_save.setGravity(Gravity.CENTER)
            btn_save.setTextSize(15.0)
            btn_save.setTypeface(AndroidUtilities.bold())
            btn_save.setTextColor(pal.on_primary)
            btn_save.setBackground(_m3_ripple(pal.primary, _m3_with_alpha(pal.on_primary, 0x33), 999, 999, 0))
            btn_save.setElevation(0.0)
            btn_save.setClickable(True)
            btn_save.setFocusable(True)

            def on_save_click(v):
                _m3_haptic(v)
                date_str = str(input_date.getText())
                do_archive = archive_checked[0]
                sheet.dismiss()
                me._process_quick_temp_sub(ch_id, acc_hash, ch_title, ch_username, date_str, do_archive)

            btn_save.setOnClickListener(OnClickListener(on_save_click))
            save_lp = LinearLayout.LayoutParams(-1, dp(48))
            save_lp.bottomMargin = dp(8)
            lay.addView(btn_save, save_lp)

            btn_cancel = TextView(a)
            btn_cancel.setText("Отмена")
            btn_cancel.setAllCaps(False)
            btn_cancel.setGravity(Gravity.CENTER)
            btn_cancel.setTextSize(14.0)
            btn_cancel.setTypeface(AndroidUtilities.bold())
            btn_cancel.setTextColor(pal.on_secondary_container)
            btn_cancel.setBackground(_m3_ripple(pal.secondary_container, _m3_with_alpha(pal.on_secondary_container, 0x22), 999, 999, 0))
            btn_cancel.setElevation(0.0)
            btn_cancel.setClickable(True)
            btn_cancel.setFocusable(True)
            btn_cancel.setOnClickListener(OnClickListener(lambda v: (_m3_haptic(v), sheet.dismiss())))
            lay.addView(btn_cancel, LinearLayout.LayoutParams(-1, dp(44)))

            sheet.setCustomView(lay)
            sheet.show()

        except Exception as e:
            BulletinHelper.show_error(f"Ошибка: {e}")

    def _process_quick_temp_sub(self, channel_id, access_hash, title, username, date_str, do_archive=False):
        if not date_str:
            BulletinHelper.show_error("Не указана дата отписки.")
            return

        leave_ts = self._parse_date(date_str)
        if leave_ts is None:
            BulletinHelper.show_error("Неверный формат даты. Используйте ГГГГ-ММ-ДД или ГГГГ-ММ-ДД ЧЧ:ММ")
            return

        if leave_ts <= int(time.time()):
            BulletinHelper.show_error("Дата отписки должна быть в будущем.")
            return

        run_on_queue(
            lambda: self._join_channel(channel_id, access_hash, title, username or "", leave_ts, do_archive),
            PLUGINS_QUEUE
        )

    # ---------------------------------------------------------------
    # Join / leave logic
    # ---------------------------------------------------------------

    def _join_channel(self, channel_id, access_hash, title, username, leave_timestamp, do_archive=False):
        req = _tl_new_compat("org.telegram.tlgen.TLMethod_channels_joinChannel", "org.telegram.tgnet.TLRPC$TL_channels_joinChannel")
        input_channel = _tl_new_compat("org.telegram.tlgen.TLGen_InputChannel_inputChannel", "org.telegram.tgnet.TLRPC$TL_inputChannel")
        if req is None or input_channel is None:
            return
        input_channel.channel_id = channel_id
        input_channel.access_hash = access_hash
        req.channel = input_channel

        me = self
        ch_id = channel_id
        acc_hash = access_hash
        ch_title = title
        uname = username
        leave_ts = leave_timestamp
        archive = do_archive

        def on_join(response, error):
            if error:
                BulletinHelper.show_error(f"Не удалось подписаться: {error.text}")
                return

            dt = datetime.datetime.fromtimestamp(leave_ts)
            date_str = dt.strftime("%Y-%m-%d %H:%M")

            entry = {
                "username": uname,
                "channel_id": int(ch_id),
                "access_hash": int(acc_hash),
                "account_id": int(UserConfig.selectedAccount),
                "leave_at": leave_ts,
                "joined": True,
                "title": ch_title,
                "label": f"{ch_title} — отписка {date_str}"
            }

            subs = me._get_subs()
            subs = [s for s in subs if s.get("channel_id") != int(ch_id)]
            subs.append(entry)
            me._save_subs(subs)

            if archive:
                run_on_queue(lambda: me._archive_chat(ch_id), PLUGINS_QUEUE, 1000)
                BulletinHelper.show_success(f"Подписка на {ch_title} + архив. Отписка: {date_str}")
            else:
                BulletinHelper.show_success(f"Подписка на {ch_title}. Отписка: {date_str}")

        callback = RequestCallback(on_join)
        send_request(req, callback)

    def _check_and_leave_expired(self):
        subs = self._get_subs()
        now = int(time.time())

        for sub in subs:
            cid = sub.get("channel_id")
            if sub.get("leave_at", 0) <= now and sub.get("joined", False):
                if cid and cid not in _leaving_channel_ids:
                    _leaving_channel_ids.add(cid)
                    self._leave_channel(sub, remove_on_success=True)

    def _leave_channel(self, sub, silent=False, remove_on_success=False):
        req = _tl_new_compat("org.telegram.tlgen.TLMethod_channels_leaveChannel", "org.telegram.tgnet.TLRPC$TL_channels_leaveChannel")
        input_channel = _tl_new_compat("org.telegram.tlgen.TLGen_InputChannel_inputChannel", "org.telegram.tgnet.TLRPC$TL_inputChannel")
        if req is None or input_channel is None:
            _leaving_channel_ids.discard(sub.get("channel_id"))
            return
        input_channel.channel_id = sub["channel_id"]
        input_channel.access_hash = sub["access_hash"]
        req.channel = input_channel

        title = sub.get("title", sub.get("username", "???"))
        is_silent = silent
        ch_title = title
        cid = sub.get("channel_id")
        acc = sub.get("account_id")
        me = self

        def on_leave(response, error):
            _leaving_channel_ids.discard(cid)
            if error:
                err_txt = str(getattr(error, "text", "") or "").upper()
                if remove_on_success and any(k in err_txt for k in ("USER_NOT_PARTICIPANT", "CHANNEL_INVALID", "CHANNEL_PRIVATE")):
                    subs = [s for s in me._get_subs() if s.get("channel_id") != cid]
                    me._save_subs(subs)
                return
            if remove_on_success:
                subs = [s for s in me._get_subs() if s.get("channel_id") != cid]
                me._save_subs(subs)
            if not is_silent:
                run_on_ui_thread(lambda: BulletinHelper.show_info(f"Отписка от {ch_title}"))

        if acc is not None:
            send_request(req, on_leave, account=int(acc))
        else:
            send_request(req, on_leave)

    def _remove_subscription(self, channel_id, also_leave=True):
        subs = self._get_subs()
        target = None
        remaining = []
        for s in subs:
            if s.get("channel_id") == channel_id:
                target = s
            else:
                remaining.append(s)
        self._save_subs(remaining)

        if target and also_leave:
            self._leave_channel(target)
            BulletinHelper.show_info(f"Отписаться от: {target.get('title', '?')}")
        elif target:
            BulletinHelper.show_info(f"Удалено: {target.get('title', '?')}")

    def _archive_chat(self, channel_id):
        try:
            mc = MessagesController.getInstance(UserConfig.selectedAccount)
            dialog_id = -channel_id

            req = _tl_new_compat("org.telegram.tlgen.TLMethod_folders_editPeerFolders", "org.telegram.tgnet.TLRPC$TL_folders_editPeerFolders")
            input_peer = _tl_new_compat("org.telegram.tlgen.TLGen_InputFolderPeer", "org.telegram.tgnet.TLRPC$TL_inputFolderPeer")
            if req is None or input_peer is None:
                return

            dialogs = mc.getAllDialogs()
            for i in range(dialogs.size()):
                try:
                    d = dialogs.get(i)
                    if d.id == dialog_id:
                        peer = mc.getInputPeer(dialog_id)
                        if peer is not None:
                            input_peer.peer = peer
                            input_peer.folder_id = 1
                            req.folder_peers.add(input_peer)

                            def on_archive(response, error):
                                pass

                            send_request(req, RequestCallback(on_archive))
                        break
                except:
                    continue
        except:
            pass

    # ---------------------------------------------------------------
    # Add by username (drawer / settings)
    # ---------------------------------------------------------------

    def _setup_drawer_menu(self):
        if self.get_setting("drawer_button", False):
            self.add_menu_item(MenuItemData(
                menu_type=MenuItemType.DRAWER_MENU,
                text="Временная подписка",
                icon="msg_calendar2",
                item_id="tempsub_drawer",
                on_click=self._on_drawer_click
            ))

    def _on_drawer_click(self, ctx):
        run_on_ui_thread(self._dlg_add_from_drawer)

    def _dlg_add_from_drawer(self):
        a = _activity()
        if not a:
            BulletinHelper.show_error("Не удалось получить активность.")
            return
        self._show_dialog_impl(a, None)

    def _show_add_dialog(self, editing_channel_id=None):
        a = _activity()
        if not a:
            BulletinHelper.show_error("Не удалось получить активность.")
            return
        self._show_dialog_impl(a, editing_channel_id)

    def _show_dialog_impl(self, activity, editing_channel_id):
        try:
            from android.widget import FrameLayout, LinearLayout, TextView, ScrollView
            from android.view import View, Gravity
            from org.telegram.ui.ActionBar import BottomSheet

            dp = AndroidUtilities.dp
            pal = _M3Palette.resolve(activity)
            nav_bottom = _m3_nav_bottom()

            is_edit = editing_channel_id is not None
            title = "Редактировать подписку" if is_edit else "Временная подписка"
            btn_text = "Сохранить" if is_edit else "Подписаться"

            sheet = BottomSheet(activity, True)
            sheet.setApplyBottomPadding(False)
            try:
                sheet.setBackgroundColor(pal.surface_container_low)
            except Exception:
                pass
            try:
                sheet.fixNavigationBar(pal.surface_container_low)
            except Exception:
                pass

            scr = ScrollView(activity)
            scr.setVerticalScrollBarEnabled(False)
            scr.setBackground(_m3_shape(pal.surface_container_low, 28, 0, 0))
            scr.setElevation(0.0)

            lay = LinearLayout(activity)
            lay.setOrientation(LinearLayout.VERTICAL)
            lay.setPadding(dp(20), dp(10), dp(20), dp(20) + nav_bottom)

            handle = View(activity)
            handle.setBackground(_m3_shape(_m3_with_alpha(pal.outline, 0x66), 999, 999, 0))
            h_lp = LinearLayout.LayoutParams(dp(36), dp(4))
            h_lp.gravity = Gravity.CENTER_HORIZONTAL
            h_lp.bottomMargin = dp(12)
            lay.addView(handle, h_lp)

            hdr_tv = TextView(activity)
            hdr_tv.setText(title)
            hdr_tv.setTextColor(pal.on_surface)
            hdr_tv.setTextSize(22.0)
            hdr_tv.setTypeface(AndroidUtilities.bold())
            hdr_tv.setPadding(0, 0, 0, dp(14))
            lay.addView(hdr_tv)

            lbl1 = TextView(activity)
            lbl1.setText("Канал")
            lbl1.setTextColor(pal.on_surface_variant)
            lbl1.setTextSize(13.0)
            lbl1.setTypeface(AndroidUtilities.bold())
            lbl1.setPadding(dp(2), 0, 0, dp(6))
            lay.addView(lbl1)

            input_username = _m3_make_input(activity, pal, "@username или t.me/link")
            lay.addView(input_username)

            lbl2 = TextView(activity)
            lbl2.setText("Дата отписки")
            lbl2.setTextColor(pal.on_surface_variant)
            lbl2.setTextSize(13.0)
            lbl2.setTypeface(AndroidUtilities.bold())
            lbl2.setPadding(dp(2), dp(16), 0, dp(2))
            lay.addView(lbl2)

            input_date = _m3_make_input(activity, pal, "ГГГГ-ММ-ДД ЧЧ:ММ")

            presets_row, preset_buttons = self._create_presets_row(activity, input_date, pal)
            if presets_row is not None:
                lay.addView(presets_row)

            lay.addView(input_date)

            hint_tv = TextView(activity)
            hint_tv.setText("Пример: 2025-12-31 или 2025-12-31 18:00")
            hint_tv.setTextColor(pal.on_surface_variant)
            hint_tv.setTextSize(12.0)
            hint_tv.setPadding(dp(4), dp(6), 0, dp(14))
            lay.addView(hint_tv)

            archive_checked = [bool(self.get_setting("auto_archive", True))]
            arc_row = LinearLayout(activity)
            arc_row.setOrientation(LinearLayout.HORIZONTAL)
            arc_row.setGravity(Gravity.CENTER_VERTICAL)
            arc_row.setBackground(_m3_ripple(pal.surface_container_high, _m3_with_alpha(pal.on_surface, 0x1A), 20, 20, 0))
            arc_row.setElevation(0.0)
            arc_row.setPadding(dp(16), dp(12), dp(14), dp(12))
            arc_row.setClickable(True)
            arc_row.setFocusable(True)

            arc_col = LinearLayout(activity)
            arc_col.setOrientation(LinearLayout.VERTICAL)
            arc_tv = TextView(activity)
            arc_tv.setText("Отправить в архив")
            arc_tv.setTextColor(pal.on_surface)
            arc_tv.setTextSize(15.0)
            arc_tv.setTypeface(AndroidUtilities.bold())
            arc_col.addView(arc_tv)

            arc_sub = TextView(activity)
            arc_sub.setText("Скрыть канал из основного списка чатов")
            arc_sub.setTextColor(pal.on_surface_variant)
            arc_sub.setTextSize(12.0)
            arc_sub.setPadding(0, dp(2), 0, 0)
            arc_col.addView(arc_sub)

            arc_lp_text = LinearLayout.LayoutParams(0, -2, 1.0)
            arc_lp_text.rightMargin = dp(10)
            arc_row.addView(arc_col, arc_lp_text)

            switch_slot = FrameLayout(activity)
            switch_slot.addView(_m3_switch_view(activity, pal, archive_checked[0]))
            arc_row.addView(switch_slot, LinearLayout.LayoutParams(-2, -2))

            def on_toggle_arc(v):
                _m3_haptic(v)
                archive_checked[0] = not archive_checked[0]
                switch_slot.removeAllViews()
                switch_slot.addView(_m3_switch_view(activity, pal, archive_checked[0]))

            arc_row.setOnClickListener(OnClickListener(on_toggle_arc))
            arc_lp = LinearLayout.LayoutParams(-1, -2)
            arc_lp.bottomMargin = dp(16)
            lay.addView(arc_row, arc_lp)

            if editing_channel_id:
                subs = self._get_subs()
                for s in subs:
                    if s.get("channel_id") == editing_channel_id:
                        input_username.setText(s.get("username", ""))
                        dt = datetime.datetime.fromtimestamp(s.get("leave_at", 0))
                        input_date.setText(dt.strftime("%Y-%m-%d %H:%M"))
                        break
            else:
                default_dt = datetime.datetime.now() + datetime.timedelta(days=7)
                input_date.setText(default_dt.strftime("%Y-%m-%d %H:%M"))
                self._preselect_preset(preset_buttons, 7)

            me = self
            edit_id = editing_channel_id

            btn_save = TextView(activity)
            btn_save.setText(btn_text)
            btn_save.setAllCaps(False)
            btn_save.setGravity(Gravity.CENTER)
            btn_save.setTextSize(15.0)
            btn_save.setTypeface(AndroidUtilities.bold())
            btn_save.setTextColor(pal.on_primary)
            btn_save.setBackground(_m3_ripple(pal.primary, _m3_with_alpha(pal.on_primary, 0x33), 999, 999, 0))
            btn_save.setElevation(0.0)
            btn_save.setClickable(True)
            btn_save.setFocusable(True)

            def on_save_click(v):
                _m3_haptic(v)
                username = str(input_username.getText())
                date_str = str(input_date.getText())
                do_archive = archive_checked[0]
                sheet.dismiss()
                me._process_add_or_edit(username, date_str, edit_id, do_archive)

            btn_save.setOnClickListener(OnClickListener(on_save_click))
            save_lp = LinearLayout.LayoutParams(-1, dp(48))
            save_lp.bottomMargin = dp(8)
            lay.addView(btn_save, save_lp)

            btn_cancel = TextView(activity)
            btn_cancel.setText("Отмена")
            btn_cancel.setAllCaps(False)
            btn_cancel.setGravity(Gravity.CENTER)
            btn_cancel.setTextSize(14.0)
            btn_cancel.setTypeface(AndroidUtilities.bold())
            btn_cancel.setTextColor(pal.on_secondary_container)
            btn_cancel.setBackground(_m3_ripple(pal.secondary_container, _m3_with_alpha(pal.on_secondary_container, 0x22), 999, 999, 0))
            btn_cancel.setElevation(0.0)
            btn_cancel.setClickable(True)
            btn_cancel.setFocusable(True)
            btn_cancel.setOnClickListener(OnClickListener(lambda v: (_m3_haptic(v), sheet.dismiss())))
            lay.addView(btn_cancel, LinearLayout.LayoutParams(-1, dp(44)))

            scr.addView(lay)
            sheet.setCustomView(scr)
            sheet.show()

        except Exception as e:
            BulletinHelper.show_error(f"Ошибка: {e}")

    def _show_edit_time_sheet(self, channel_id):
        a = _activity()
        if not a:
            return
        subs = self._get_subs()
        target = None
        for s in subs:
            if s.get("channel_id") == channel_id:
                target = s
                break
        if not target:
            return

        dex = _get_dex()
        if dex.ensure_loaded():
            try:
                from java import dynamic_proxy
                Runnable = find_class("java.lang.Runnable")
                me = self
                cid = channel_id
                title = target.get("title", target.get("username", "Канал"))
                initial_leave = int(target.get("leave_at", 0) or 0)

                class EditConfirmRunnable(dynamic_proxy(Runnable)):
                    def run(self_r):
                        try:
                            if not bool(dex.get_field("lastResultConfirmed", False)):
                                return
                            new_ts = int(dex.get_field("lastResultLeaveAt", 0))
                            if new_ts <= int(time.time()):
                                return
                            cur_subs = me._get_subs()
                            dt = datetime.datetime.fromtimestamp(new_ts)
                            for item in cur_subs:
                                if item.get("channel_id") == cid:
                                    item["leave_at"] = new_ts
                                    item["label"] = f"{item.get('title', '?')} — отписка {dt.strftime('%Y-%m-%d %H:%M')}"
                                    break
                            me._save_subs(cur_subs)
                            BulletinHelper.show_success(f"Время обновлено: {dt.strftime('%d.%m.%Y %H:%M')}")
                        except Exception:
                            _log_err(me, "temp_sub: edit sheet confirm error")

                dex.call("pyShowScheduleSheet", a, title, initial_leave, False, True, EditConfirmRunnable())
                return
            except Exception:
                _log_err(self, "temp_sub: native edit sheet error")

        self._show_add_dialog(channel_id)

    def _open_channel_chat(self, channel_id):
        try:
            frag = get_last_fragment()
            if frag is None:
                return
            from android.os import Bundle
            ChatActivityCls = find_class("org.telegram.ui.ChatActivity")
            if ChatActivityCls is None:
                return
            bundle = Bundle()
            bundle.putLong("chat_id", int(channel_id))
            frag.presentFragment(ChatActivityCls(bundle))
        except Exception:
            _log_err(self, "temp_sub: open chat error")

    def _show_item_actions(self, channel_id):
        a = _activity()
        if not a:
            return

        subs = self._get_subs()
        target = None
        for s in subs:
            if s.get("channel_id") == channel_id:
                target = s
                break

        if not target:
            return

        title = target.get("title", target.get("username", "???"))
        uname = str(target.get("username", "") or "").lstrip("@")
        leave_at = int(target.get("leave_at", 0) or 0)
        rem_sec = leave_at - int(time.time())
        rem_str = self._format_remaining(leave_at)
        dt_str = datetime.datetime.fromtimestamp(leave_at).strftime("%d.%m.%Y %H:%M") if leave_at > 0 else ""
        sub_line = f"@{uname} · {dt_str}" if uname and dt_str else (f"@{uname}" if uname else dt_str)
        urgency = 0 if rem_sec <= 3600 else (1 if rem_sec <= 86400 else 2)

        me = self
        cid = channel_id

        def dispatch_choice(which):
            if which == 0:
                run_on_ui_thread(lambda: me._open_channel_chat(cid))
            elif which == 1:
                run_on_ui_thread(lambda: me._show_edit_time_sheet(cid))
            elif which == 2:
                me._remove_subscription(cid, also_leave=True)
            elif which == 3:
                me._remove_subscription(cid, also_leave=False)

        dex = _get_dex()
        if dex.ensure_loaded():
            try:
                from java import dynamic_proxy
                Runnable = find_class("java.lang.Runnable")

                class ActionSelectRunnable(dynamic_proxy(Runnable)):
                    def run(self_r):
                        try:
                            choice = int(dex.get_field("lastActionChoice", -1))
                            if choice >= 0:
                                dispatch_choice(choice)
                        except Exception:
                            _log_err(me, "temp_sub: action sheet callback error")

                dex.call("pyShowItemActionsSheet", a, str(title), str(sub_line), str(rem_str), int(urgency), ActionSelectRunnable())
                return
            except Exception:
                _log_err(self, "temp_sub: native action sheet error")

        def on_item_click(bld, which):
            bld.dismiss()
            dispatch_choice(which)

        builder = AlertDialogBuilder(a)
        builder.set_title(title)
        builder.set_items(
            ["Открыть канал", "Изменить время отписки", "Отписаться и удалить", "Удалить из списка (остаться)"],
            on_item_click
        )
        builder.set_negative_button("Отмена", lambda bld, w: bld.dismiss())
        builder.show()

    def _process_add_or_edit(self, username, date_str, editing_id, do_archive=False):
        if not username or not date_str:
            BulletinHelper.show_error("Заполните оба поля.")
            return

        leave_ts = self._parse_date(date_str)
        if leave_ts is None:
            BulletinHelper.show_error("Неверный формат даты. Используйте ГГГГ-ММ-ДД или ГГГГ-ММ-ДД ЧЧ:ММ")
            return

        if leave_ts <= int(time.time()):
            BulletinHelper.show_error("Дата отписки должна быть в будущем.")
            return

        if editing_id:
            subs = self._get_subs()
            old_entry = None
            remaining = []
            for s in subs:
                if s.get("channel_id") == editing_id:
                    old_entry = s
                else:
                    remaining.append(s)
            self._save_subs(remaining)

            old_username = old_entry.get("username", "") if old_entry else ""
            new_username = username.strip().lstrip("@").replace("https://t.me/", "").replace("t.me/", "")

            if old_username != new_username:
                if old_entry:
                    self._leave_channel(old_entry, silent=True)
                run_on_queue(lambda: self._add_subscription(username, leave_ts, do_archive), PLUGINS_QUEUE)
            else:
                if old_entry:
                    old_entry["leave_at"] = leave_ts
                    dt = datetime.datetime.fromtimestamp(leave_ts)
                    old_entry["label"] = f"{old_entry.get('title', '?')} — отписка {dt.strftime('%Y-%m-%d %H:%M')}"
                    remaining.append(old_entry)
                    self._save_subs(remaining)
                    BulletinHelper.show_success(f"Дата обновлена: {dt.strftime('%Y-%m-%d %H:%M')}")
        else:
            run_on_queue(lambda: self._add_subscription(username, leave_ts, do_archive), PLUGINS_QUEUE)

    def _add_subscription(self, username, leave_timestamp, do_archive=False):
        username = username.strip().lstrip("@").replace("https://t.me/", "").replace("t.me/", "")
        if not username:
            BulletinHelper.show_error("Username не может быть пустым.")
            return

        req = _tl_new_compat("org.telegram.tlgen.TLMethod_contacts_resolveUsername", "org.telegram.tgnet.TLRPC$TL_contacts_resolveUsername")
        if req is None:
            BulletinHelper.show_error("resolveUsername недоступен.")
            return
        req.username = username

        me = self
        leave_ts = leave_timestamp
        uname = username
        archive = do_archive

        def on_resolve(response, error):
            if error:
                BulletinHelper.show_error(f"Ошибка: {error.text}")
                return

            resolved = response
            if not resolved or not resolved.chats or resolved.chats.isEmpty():
                BulletinHelper.show_error("Канал не найден.")
                return

            chat = resolved.chats.get(0)
            channel_id = chat.id
            access_hash = chat.access_hash
            title = chat.title

            mc = MessagesController.getInstance(UserConfig.selectedAccount)
            mc.putChats(resolved.chats, False)
            mc.putUsers(resolved.users, False)

            me._join_channel(channel_id, access_hash, title, uname, leave_ts, archive)

        callback = RequestCallback(on_resolve)
        send_request(req, callback)

    # ---------------------------------------------------------------
    # Periodic checks
    # ---------------------------------------------------------------

    def _schedule_periodic_check(self):
        global _check_task_scheduled
        if not self.get_setting("frequent_check", False):
            _check_task_scheduled = False
            return
        if _check_task_scheduled:
            return

        interval_minutes = self.get_setting("check_interval", 30)
        try:
            interval_ms = max(1, int(interval_minutes)) * 60 * 1000
        except (ValueError, TypeError):
            interval_ms = 30 * 60 * 1000

        _check_task_scheduled = True
        run_on_queue(
            lambda: self._run_periodic_check(interval_ms),
            PLUGINS_QUEUE,
            interval_ms
        )

    def _run_periodic_check(self, interval_ms):
        global _check_task_scheduled
        if not _check_task_scheduled:
            return
        if not self.get_setting("frequent_check", False):
            _check_task_scheduled = False
            return

        self._check_and_leave_expired()

        run_on_queue(
            lambda: self._run_periodic_check(interval_ms),
            PLUGINS_QUEUE,
            interval_ms
        )

    # ---------------------------------------------------------------
    # Settings
    # ---------------------------------------------------------------

    def _ensure_data(self):
        subs = self.get_setting("subscriptions", None)
        if subs is None:
            self.set_setting("subscriptions", "[]")

    def _get_subs(self):
        raw = self.get_setting("subscriptions", "[]")
        try:
            return json.loads(raw)
        except:
            return []

    def _save_subs(self, subs):
        self.set_setting("subscriptions", json.dumps(subs), reload_settings=True)
        self._sync_dex_state()

    def _format_remaining(self, leave_ts):
        rem = int(leave_ts) - int(time.time())
        if rem <= 0:
            return "истекло"
        mins = rem // 60
        if mins >= 1440:
            d = mins // 1440
            h = (mins % 1440) // 60
            return f"{d}д {h}ч" if h > 0 else f"{d}д"
        if mins >= 60:
            h = mins // 60
            m = mins % 60
            return f"{h}ч {m}м" if m > 0 else f"{h}ч"
        return f"{max(1, mins)}м"

    def _on_badge_toggle(self, enabled):
        try:
            _get_dex().call("pySetBadgeEnabled", bool(enabled))
        except Exception:
            pass

    def _parse_date(self, date_str):
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                dt = datetime.datetime.strptime(date_str.strip(), fmt)
                return int(dt.timestamp())
            except ValueError:
                continue
        return None

    def _on_add_click(self, view):
        username = self.get_setting("input_username", "")
        date_str = self.get_setting("input_date", "")
        do_archive = self.get_setting("auto_archive", False)
        self._process_add_or_edit(username, date_str, None, do_archive)

    def _on_check_now_click(self, view):
        run_on_queue(self._check_and_leave_expired, PLUGINS_QUEUE)
        BulletinHelper.show_info("Проверка подписок запущена...")

    def _on_drawer_toggle(self, enabled):
        if enabled:
            self._setup_drawer_menu()
        else:
            self.remove_menu_item("tempsub_drawer")

    def _on_frequent_check_toggle(self, enabled):
        global _check_task_scheduled
        if enabled:
            self._schedule_periodic_check()
        else:
            _check_task_scheduled = False

    def _open_url(self, url):
        def handler(view):
            try:
                from org.telegram.messenger.browser import Browser
                a = _activity()
                if a:
                    Browser.openUrl(a, url)
                else:
                    BulletinHelper.show_error("Не удалось получить активность для открытия ссылки")
            except:
                BulletinHelper.show_error("Не удалось получить активность для открытия ссылки")
        return handler

    def create_settings(self):
        try:
            items = self._inner_create_settings()
        except Exception:
            items = []
        if hasattr(self, '_author_helper'):
            return self._author_helper.append_settings(items)
        return items

    def _inner_create_settings(self):
        me = self
        default_date = (datetime.datetime.now() + datetime.timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
        items = [
            Header(text="Быстрая настройка подписки"),
            Input(
                key="input_username",
                text="Username канала",
                default="",
                subtext="Пример: @durov или t.me/durov",
                icon="msg_channel",
            ),
            Input(
                key="input_date",
                text="Дата отписки",
                default=default_date,
                subtext="Формат: ГГГГ-ММ-ДД или ГГГГ-ММ-ДД ЧЧ:ММ",
                icon="msg_calendar2",
            ),
            Switch(
                key="auto_archive",
                text="Автоархивация",
                default=True,
                icon="msg_archive",
            ),
            Text(
                text="Подписаться",
                icon="msg_arrow_forward",
                on_click=me._on_add_click,
            ),
            Divider(),
            Header(text="Мониторинг"),
            Text(
                text="Проверить подписки",
                icon="msg_retry",
                on_click=me._on_check_now_click,
            ),
            Switch(
                key="drawer_button",
                text="Кнопка в меню",
                default=False,
                subtext="Отображать пункт «Временная подписка» в главном меню",
                icon="msg_list",
                on_change=me._on_drawer_toggle,
            ),
            Switch(
                key="chat_list_badge",
                text="Метка в списке чатов",
                default=True,
                subtext="Показывать оставшееся время до отписки на аватарке",
                icon="msg_autodelete",
                on_change=me._on_badge_toggle,
            ),
            Divider(),
            Header(text="Отписка"),
            Switch(
                key="frequent_check",
                text="Частая проверка",
                default=False,
                subtext="Проверять подписки периодически, а не только при запуске приложения",
                icon="msg_recent",
                on_change=me._on_frequent_check_toggle,
            ),
        ]

        if me.get_setting("frequent_check", False):
            items.append(
                Input(
                    key="check_interval",
                    text="Интервал (минуты)",
                    default="30",
                    subtext="Как часто проверять (по умолчанию 30 минут)",
                    icon="msg_autodelete",
                )
            )

        subs = sorted(me._get_subs(), key=lambda s: s.get("leave_at", 0))
        if subs:
            items.append(Divider())
            items.append(Header(text=f"Активные подписки ({len(subs)})"))
            for sub in subs:
                leave_at = sub.get("leave_at", 0)
                dt = datetime.datetime.fromtimestamp(leave_at)
                date_str = dt.strftime("%d.%m.%Y %H:%M")
                rem_str = me._format_remaining(leave_at)
                title = sub.get("title", sub.get("username", "???"))
                uname = sub.get("username", "")
                ch_id = sub.get("channel_id", 0)
                sub_line = f"Через {rem_str} · {date_str}"
                if uname:
                    sub_line = f"@{uname.lstrip('@')} · {sub_line}"

                def make_click_handler(cid):
                    return lambda v: run_on_ui_thread(lambda: me._show_item_actions(cid))

                items.append(
                    Text(
                        text=title,
                        subtext=sub_line,
                        icon="msg_channel",
                        on_click=make_click_handler(ch_id),
                    )
                )
            items.append(
                Divider(text="Нажмите на канал, чтобы открыть, изменить время или отписаться")
            )
        else:
            items.append(Divider())
            items.append(
                Text(
                    text="Нет активных подписок",
                    subtext="Откройте любой канал и нажмите кнопку календаря рядом с «Подписаться»",
                    icon="msg_info",
                )
            )

        return items

# __DEX_BEGIN__
_DEX_PAYLOAD = ""
# __DEX_END__
