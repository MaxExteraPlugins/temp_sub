package com.exteraplugins.temp_sub;

import android.app.Activity;
import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.os.Build;
import android.text.TextUtils;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;
import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.ApplicationLoader;
import org.telegram.messenger.ImageReceiver;
import org.telegram.messenger.LocaleController;
import org.telegram.ui.ActionBar.BottomSheet;
import org.telegram.ui.ActionBar.Theme;
import org.telegram.ui.Cells.DialogCell;
import org.telegram.ui.Components.LayoutHelper;
import org.telegram.ui.Components.NumberPicker;
import org.telegram.ui.Components.ScaleStateListAnimator;

import java.lang.reflect.Field;
import java.text.SimpleDateFormat;
import java.util.Calendar;
import java.util.Date;
import java.util.Locale;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicBoolean;

import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;

public class Main {
    private static final String TAG = "TempSub";
    public static final String VERSION = "3.2.0";
    public static final int VERSION_CODE = 3200;

    private static final AtomicBoolean hooksInstalled = new AtomicBoolean(false);
    private static final java.util.List<XC_MethodHook.Unhook> dialogCellUnhooks = new java.util.concurrent.CopyOnWriteArrayList<>();
    private static final ConcurrentHashMap<Long, Long> subsByDialogId = new ConcurrentHashMap<>();
    private static final ConcurrentHashMap<Long, Integer> subAccountByDialogId = new ConcurrentHashMap<>();
    private static volatile boolean badgeEnabled = true;

    private static Field avatarImageField;
    private static boolean avatarFieldSearched = false;
    private static Paint badgeBgPaint;
    private static Paint badgeBorderPaint;
    private static Paint badgeTextPaint;
    private static Paint.FontMetrics cachedFontMetrics;
    private static final RectF badgeRect = new RectF();
    private static volatile boolean cachedRu = true;
    private static volatile long lastLocaleCheckMs = 0L;
    private static final ConcurrentHashMap<Long, long[]> badgeTextCacheMeta = new ConcurrentHashMap<>();
    private static final ConcurrentHashMap<Long, String> badgeTextCacheStr = new ConcurrentHashMap<>();
    private static final ConcurrentHashMap<Long, Float> badgeTextCacheW = new ConcurrentHashMap<>();

    // Cached M3Palette for fast DialogCell.onDraw badge rendering
    private static volatile M3Palette cachedDrawPalette = null;
    private static volatile boolean cachedDrawDark = false;
    private static volatile long lastDrawPaletteMs = 0L;

    // Result bridge for pyShowScheduleSheet -> Python Runnable callback
    public static volatile long lastResultLeaveAt = 0L;
    public static volatile boolean lastResultArchive = true;
    public static volatile boolean lastResultConfirmed = false;

    // Result bridge for pyShowItemActionsSheet -> Python Runnable callback
    public static volatile int lastActionChoice = -1;

    // ------------------------------------------------------------------
    // Material Design 3 (M3 / Material You) Semantic Color Tokens
    // Supports Android 12+ Dynamic Color with tonal M3 fallback
    // ------------------------------------------------------------------

    public static class M3Palette {
        public final boolean dark;
        public final int surface;
        public final int surfaceContainerLow;
        public final int surfaceContainer;
        public final int surfaceContainerHigh;
        public final int surfaceContainerHighest;

        public final int primary;
        public final int onPrimary;
        public final int primaryContainer;
        public final int onPrimaryContainer;

        public final int secondaryContainer;
        public final int onSecondaryContainer;

        public final int errorContainer;
        public final int onErrorContainer;

        public final int onSurface;
        public final int onSurfaceVariant;
        public final int outline;
        public final int outlineVariant;

        // Semantic urgency colors (harmonized M3 foreground, tonal container & badge pills)
        public final int urgentFg;
        public final int urgentBg;
        public final int urgentPillBg;
        public final int urgentPillFg;
        public final int soonFg;
        public final int soonBg;
        public final int soonPillBg;
        public final int soonPillFg;
        public final int normalFg;
        public final int normalBg;

        private static int getSysColor(Context ctx, String name, int fallback) {
            if (ctx != null && Build.VERSION.SDK_INT >= 31) {
                try {
                    int id = ctx.getResources().getIdentifier(name, "color", "android");
                    if (id != 0) {
                        return ctx.getColor(id);
                    }
                } catch (Throwable ignored) {}
            }
            return fallback;
        }

        private static int blend(int color1, int color2, float ratio) {
            float inv = 1.0f - ratio;
            int r = (int) (Color.red(color1) * inv + Color.red(color2) * ratio);
            int g = (int) (Color.green(color1) * inv + Color.green(color2) * ratio);
            int b = (int) (Color.blue(color1) * inv + Color.blue(color2) * ratio);
            return Color.rgb(Math.min(255, Math.max(0, r)), Math.min(255, Math.max(0, g)), Math.min(255, Math.max(0, b)));
        }

        public static M3Palette resolve(Context ctx) {
            boolean isDark = false;
            try {
                isDark = Theme.isCurrentThemeDark();
            } catch (Throwable ignored) {}
            Context c = ctx != null ? ctx : ApplicationLoader.applicationContext;
            return new M3Palette(c, isDark);
        }

        private M3Palette(Context ctx, boolean isDark) {
            this.dark = isDark;
            if (isDark) {
                int n900 = getSysColor(ctx, "system_neutral1_900", 0xFF191C20);
                int n800 = getSysColor(ctx, "system_neutral1_800", 0xFF2E3135);
                int n1000 = getSysColor(ctx, "system_neutral1_1000", 0xFF0C0E12);
                int n100 = getSysColor(ctx, "system_neutral1_100", 0xFFE2E2E9);
                int nv200 = getSysColor(ctx, "system_neutral2_200", 0xFFC4C6D0);
                int nv400 = getSysColor(ctx, "system_neutral2_400", 0xFF8E9099);
                int nv700 = getSysColor(ctx, "system_neutral2_700", 0xFF44474F);

                this.surface = blend(n900, n1000, 0.55f);
                this.surfaceContainerLow = blend(n900, n1000, 0.25f);
                this.surfaceContainer = n900;
                this.surfaceContainerHigh = blend(n900, n800, 0.45f);
                this.surfaceContainerHighest = blend(n900, n800, 0.85f);

                this.primary = getSysColor(ctx, "system_accent1_200", 0xFFB0C6FF);
                this.onPrimary = getSysColor(ctx, "system_accent1_800", 0xFF002D6E);
                this.primaryContainer = getSysColor(ctx, "system_accent1_700", 0xFF28437F);
                this.onPrimaryContainer = getSysColor(ctx, "system_accent1_100", 0xFFD9E2FF);

                this.secondaryContainer = getSysColor(ctx, "system_accent2_700", 0xFF3E4759);
                this.onSecondaryContainer = getSysColor(ctx, "system_accent2_100", 0xFFDAE2F9);

                this.errorContainer = 0xFF5C1A1B;
                this.onErrorContainer = 0xFFFFDAD6;

                this.onSurface = n100;
                this.onSurfaceVariant = nv200;
                this.outline = nv400;
                this.outlineVariant = nv700;

                this.urgentFg = 0xFFFF8982;
                this.urgentBg = 0x33EF4444;
                this.urgentPillBg = 0xFFD94A4A;
                this.urgentPillFg = 0xFFFFF5F5;
                this.soonFg = 0xFFFFB25E;
                this.soonBg = 0x2EFF9500;
                this.soonPillBg = 0xFFD97D1E;
                this.soonPillFg = 0xFFFFF8F0;
                this.normalFg = 0xFF5EE0A0;
                this.normalBg = 0x2834D399;
            } else {
                int n10 = getSysColor(ctx, "system_neutral1_10", 0xFFFBFBFF);
                int n50 = getSysColor(ctx, "system_neutral1_50", 0xFFF0F1F8);
                int n100 = getSysColor(ctx, "system_neutral1_100", 0xFFE3E5EE);
                int n900 = getSysColor(ctx, "system_neutral1_900", 0xFF1A1B20);
                int nv700 = getSysColor(ctx, "system_neutral2_700", 0xFF45464F);
                int nv500 = getSysColor(ctx, "system_neutral2_500", 0xFF757780);
                int nv200 = getSysColor(ctx, "system_neutral2_200", 0xFFC5C6D0);

                this.surface = blend(n10, n50, 0.25f);
                this.surfaceContainerLow = blend(n10, n50, 0.55f);
                this.surfaceContainer = n50;
                this.surfaceContainerHigh = blend(n50, n100, 0.50f);
                this.surfaceContainerHighest = n100;

                this.primary = getSysColor(ctx, "system_accent1_600", 0xFF3E5AA9);
                this.onPrimary = 0xFFFDFDFF;
                this.primaryContainer = getSysColor(ctx, "system_accent1_100", 0xFFD9E2FF);
                this.onPrimaryContainer = getSysColor(ctx, "system_accent1_900", 0xFF001945);

                this.secondaryContainer = getSysColor(ctx, "system_accent2_100", 0xFFDAE2F9);
                this.onSecondaryContainer = getSysColor(ctx, "system_accent2_900", 0xFF131C2B);

                this.errorContainer = 0xFFFCE4E4;
                this.onErrorContainer = 0xFF8C1D18;

                this.onSurface = n900;
                this.onSurfaceVariant = nv700;
                this.outline = nv500;
                this.outlineVariant = nv200;

                this.urgentFg = 0xFFB3261E;
                this.urgentBg = 0x22DC2626;
                this.urgentPillBg = 0xFFC62828;
                this.urgentPillFg = 0xFFFFF8F8;
                this.soonFg = 0xFFC25E00;
                this.soonBg = 0x1FED6C02;
                this.soonPillBg = 0xFFD97706;
                this.soonPillFg = 0xFFFFFBF5;
                this.normalFg = 0xFF147A4B;
                this.normalBg = 0x1E10B981;
            }
        }
    }

    public static Drawable createM3Ripple(int bgColor, int rippleColor, float topRadiusDp, float bottomRadiusDp, int strokeColor) {
        float tR = AndroidUtilities.dp(topRadiusDp);
        float bR = AndroidUtilities.dp(bottomRadiusDp);
        float[] radii = new float[] { tR, tR, tR, tR, bR, bR, bR, bR };

        GradientDrawable content = new GradientDrawable();
        content.setColor(bgColor);
        content.setCornerRadii(radii);
        if (strokeColor != 0) {
            content.setStroke(AndroidUtilities.dp(1), strokeColor);
        }

        GradientDrawable mask = new GradientDrawable();
        mask.setColor(0xFFFFFFFF);
        mask.setCornerRadii(radii);

        return new RippleDrawable(ColorStateList.valueOf(rippleColor), content, mask);
    }

    public static GradientDrawable createM3Shape(int bgColor, float topRadiusDp, float bottomRadiusDp, int strokeColor) {
        float tR = AndroidUtilities.dp(topRadiusDp);
        float bR = AndroidUtilities.dp(bottomRadiusDp);
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(bgColor);
        gd.setCornerRadii(new float[] { tR, tR, tR, tR, bR, bR, bR, bR });
        if (strokeColor != 0) {
            gd.setStroke(AndroidUtilities.dp(1), strokeColor);
        }
        return gd;
    }

    private static View createM3SwitchView(Context context, M3Palette pal, boolean checked) {
        FrameLayout track = new FrameLayout(context);
        int trackW = AndroidUtilities.dp(48);
        int trackH = AndroidUtilities.dp(28);
        track.setLayoutParams(new FrameLayout.LayoutParams(trackW, trackH));

        int trackBg = checked ? pal.primary : pal.surfaceContainerHighest;
        int trackStroke = checked ? 0 : pal.outline;
        track.setBackground(createM3Shape(trackBg, 999, 999, trackStroke));

        View thumb = new View(context);
        int thumbSize = AndroidUtilities.dp(checked ? 20 : 14);
        FrameLayout.LayoutParams thumbLp = new FrameLayout.LayoutParams(thumbSize, thumbSize);
        thumbLp.gravity = Gravity.CENTER_VERTICAL | (checked ? Gravity.RIGHT : Gravity.LEFT);
        if (checked) {
            thumbLp.rightMargin = AndroidUtilities.dp(4);
        } else {
            thumbLp.leftMargin = AndroidUtilities.dp(7);
        }
        thumb.setBackground(createM3Shape(checked ? pal.onPrimary : pal.outline, 999, 999, 0));
        track.addView(thumb, thumbLp);

        return track;
    }

    private static M3Palette getDrawPalette(Context ctx) {
        long now = System.currentTimeMillis();
        boolean isDark = false;
        try {
            isDark = Theme.isCurrentThemeDark();
        } catch (Throwable ignored) {}
        M3Palette p = cachedDrawPalette;
        if (p != null && cachedDrawDark == isDark && (now - lastDrawPaletteMs) < 5000L) {
            return p;
        }
        p = M3Palette.resolve(ctx);
        cachedDrawPalette = p;
        cachedDrawDark = isDark;
        lastDrawPaletteMs = now;
        return p;
    }

    private static int getNavBottomInset() {
        try {
            return Math.max(0, AndroidUtilities.navigationBarHeight);
        } catch (Throwable ignored) {
            return 0;
        }
    }

    public static void load() {
        Log.d(TAG, "DEX module loaded v" + VERSION);
        installDialogCellHook();
    }

    public static void unload() {
        badgeEnabled = false;
        for (XC_MethodHook.Unhook u : dialogCellUnhooks) {
            try {
                if (u != null) u.unhook();
            } catch (Throwable ignored) {}
        }
        dialogCellUnhooks.clear();
        hooksInstalled.set(false);
        subsByDialogId.clear();
        subAccountByDialogId.clear();
        badgeTextCacheMeta.clear();
        badgeTextCacheStr.clear();
        badgeTextCacheW.clear();
        cachedDrawPalette = null;
        Log.d(TAG, "DEX module unloaded");
    }

    public static void pySetBadgeEnabled(boolean enabled) {
        badgeEnabled = enabled;
    }

    public static void pySyncSubs(String json) {
        ConcurrentHashMap<Long, Long> next = new ConcurrentHashMap<>();
        ConcurrentHashMap<Long, Integer> nextAcc = new ConcurrentHashMap<>();
        if (json != null && !json.isEmpty()) {
            try {
                JSONArray arr = new JSONArray(json);
                for (int i = 0; i < arr.length(); i++) {
                    JSONObject obj = arr.optJSONObject(i);
                    if (obj == null) continue;
                    long channelId = obj.optLong("channel_id", 0L);
                    long leaveAt = obj.optLong("leave_at", 0L);
                    boolean joined = obj.optBoolean("joined", true);
                    int accId = obj.optInt("account_id", -1);
                    if (channelId > 0 && leaveAt > 0 && joined) {
                        next.put(-channelId, leaveAt);
                        if (accId >= 0) {
                            nextAcc.put(-channelId, accId);
                        }
                    }
                }
            } catch (Throwable t) {
                Log.e(TAG, "pySyncSubs parse error", t);
            }
        }
        subsByDialogId.clear();
        subsByDialogId.putAll(next);
        subAccountByDialogId.clear();
        subAccountByDialogId.putAll(nextAcc);
        badgeTextCacheMeta.clear();
        badgeTextCacheStr.clear();
        badgeTextCacheW.clear();
    }

    private static boolean isRuLocale() {
        long now = System.currentTimeMillis();
        if (now - lastLocaleCheckMs < 10000L) {
            return cachedRu;
        }
        lastLocaleCheckMs = now;
        try {
            String lang = LocaleController.getInstance().getCurrentLocale().getLanguage();
            if (lang != null) {
                lang = lang.toLowerCase(Locale.US);
                cachedRu = "ru".equals(lang) || "be".equals(lang) || "uk".equals(lang) || "kk".equals(lang);
                return cachedRu;
            }
        } catch (Throwable ignored) {
        }
        return cachedRu;
    }

    private static void installDialogCellHook() {
        if (!hooksInstalled.compareAndSet(false, true)) {
            return;
        }
        try {
            dialogCellUnhooks.addAll(XposedBridge.hookAllMethods(DialogCell.class, "onDraw", new XC_MethodHook() {
                @Override
                public void afterHookedMethod(MethodHookParam param) {
                    if (!badgeEnabled || subsByDialogId.isEmpty()) {
                        return;
                    }
                    Object obj = param.thisObject;
                    if (!(obj instanceof DialogCell) || param.args == null || param.args.length == 0) {
                        return;
                    }
                    if (!(param.args[0] instanceof Canvas)) {
                        return;
                    }
                    DialogCell cell = (DialogCell) obj;
                    long dialogId = cell.getDialogId();
                    if (dialogId >= 0) {
                        return;
                    }
                    Long leaveAtObj = subsByDialogId.get(dialogId);
                    if (leaveAtObj == null) {
                        return;
                    }
                    Integer reqAcc = subAccountByDialogId.get(dialogId);
                    if (reqAcc != null && reqAcc.intValue() != org.telegram.messenger.UserConfig.selectedAccount) {
                        return;
                    }
                    drawRemainingBadge(cell, (Canvas) param.args[0], dialogId, leaveAtObj);
                }
            }));
        } catch (Throwable t) {
            hooksInstalled.set(false);
            Log.e(TAG, "installDialogCellHook error", t);
        }
    }

    private static ImageReceiver getAvatarImage(DialogCell cell) {
        try {
            if (cell.avatarImage != null) {
                return cell.avatarImage;
            }
        } catch (Throwable ignored) {
        }
        try {
            if (!avatarFieldSearched) {
                avatarFieldSearched = true;
                Field f = DialogCell.class.getDeclaredField("avatarImage");
                f.setAccessible(true);
                avatarImageField = f;
            }
            if (avatarImageField != null) {
                Object val = avatarImageField.get(cell);
                if (val instanceof ImageReceiver) {
                    return (ImageReceiver) val;
                }
            }
        } catch (Throwable ignored) {
        }
        return null;
    }

    private static String formatCompactRemaining(long remSec, boolean ru) {
        if (remSec <= 0) {
            return ru ? "0м" : "0m";
        }
        long mins = remSec / 60L;
        if (mins >= 1440L) {
            return (mins / 1440L) + (ru ? "д" : "d");
        }
        if (mins >= 60L) {
            return (mins / 60L) + (ru ? "ч" : "h");
        }
        return Math.max(1L, mins) + (ru ? "м" : "m");
    }

    private static void drawRemainingBadge(DialogCell cell, Canvas canvas, long dialogId, long leaveAt) {
        ImageReceiver img = getAvatarImage(cell);
        if (img == null) {
            return;
        }
        float w = img.getImageWidth();
        if (w <= 0f) {
            return;
        }

        if (badgeBgPaint == null) {
            badgeBgPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
            badgeBgPaint.setStyle(Paint.Style.FILL);
        }
        if (badgeBorderPaint == null) {
            badgeBorderPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
            badgeBorderPaint.setStyle(Paint.Style.FILL);
        }
        if (badgeTextPaint == null) {
            badgeTextPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
            badgeTextPaint.setTypeface(AndroidUtilities.bold());
            badgeTextPaint.setTextSize(AndroidUtilities.dp(10));
            cachedFontMetrics = badgeTextPaint.getFontMetrics();
        }

        long nowSec = System.currentTimeMillis() / 1000L;
        long rem = leaveAt - nowSec;
        long minuteBucket = rem <= 0L ? 0L : (rem / 60L);
        boolean ru = isRuLocale();
        long[] meta = badgeTextCacheMeta.get(dialogId);
        String text = null;
        Float twObj = null;
        if (meta != null && meta[0] == minuteBucket && meta[1] == (ru ? 1L : 0L)) {
            text = badgeTextCacheStr.get(dialogId);
            twObj = badgeTextCacheW.get(dialogId);
        }
        if (text == null || twObj == null) {
            text = formatCompactRemaining(rem, ru);
            twObj = badgeTextPaint.measureText(text);
            badgeTextCacheMeta.put(dialogId, new long[]{minuteBucket, ru ? 1L : 0L});
            badgeTextCacheStr.put(dialogId, text);
            badgeTextCacheW.put(dialogId, twObj);
        }

        M3Palette pal = getDrawPalette(cell.getContext());
        int pillColor;
        int pillTextColor;
        if (rem <= 3600L) {
            pillColor = pal.urgentPillBg;
            pillTextColor = pal.urgentPillFg;
        } else if (rem <= 86400L) {
            pillColor = pal.soonPillBg;
            pillTextColor = pal.soonPillFg;
        } else {
            pillColor = pal.primary;
            pillTextColor = pal.onPrimary;
        }

        int borderColor;
        try {
            borderColor = Theme.getColor(Theme.key_windowBackgroundWhite);
        } catch (Throwable t) {
            borderColor = pal.surface;
        }

        float cx = img.getImageX() + w / 2f;
        float cy = img.getImageY() + w / 2f;
        float r = w / 2f + AndroidUtilities.dp(2);

        float tw = twObj;
        float padH = AndroidUtilities.dp(4.5f);
        float pillH = AndroidUtilities.dp(14);
        float pillW = tw + padH * 2f;

        float right = Math.min(cx + r + AndroidUtilities.dp(2), cell.getWidth() - AndroidUtilities.dp(2));
        float bottom = cy + r + AndroidUtilities.dp(1);
        float left = right - pillW;
        float top = bottom - pillH;
        float radius = pillH / 2f;

        float border = AndroidUtilities.dp(1.5f);
        badgeBorderPaint.setColor(borderColor);
        badgeRect.set(left - border, top - border, right + border, bottom + border);
        canvas.drawRoundRect(badgeRect, radius + border, radius + border, badgeBorderPaint);

        badgeBgPaint.setColor(pillColor);
        badgeRect.set(left, top, right, bottom);
        canvas.drawRoundRect(badgeRect, radius, radius, badgeBgPaint);

        badgeTextPaint.setColor(pillTextColor);
        Paint.FontMetrics fm = cachedFontMetrics != null ? cachedFontMetrics : badgeTextPaint.getFontMetrics();
        float textY = (top + bottom) / 2f - (fm.ascent + fm.descent) / 2f;
        canvas.drawText(text, left + padH, textY, badgeTextPaint);
    }

    // ---------------------------------------------------------------
    // Material Design 3 BottomSheet date/time picker
    // ---------------------------------------------------------------

    public static void pyShowScheduleSheet(
            final Activity activity,
            final String title,
            final long initialLeaveAt,
            final boolean initialArchive,
            final boolean isEdit,
            final Runnable onConfirm
    ) {
        if (activity == null) {
            return;
        }
        lastResultConfirmed = false;
        final boolean ru = isRuLocale();
        final M3Palette pal = M3Palette.resolve(activity);

        final BottomSheet sheet = new BottomSheet(activity, false);
        sheet.setApplyBottomPadding(false);
        try {
            sheet.setBackgroundColor(pal.surfaceContainerLow);
        } catch (Throwable ignored) {}
        try {
            sheet.fixNavigationBar(pal.surfaceContainerLow);
        } catch (Throwable ignored) {}

        int navBottom = getNavBottomInset();

        LinearLayout root = new LinearLayout(activity);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackground(createM3Shape(pal.surfaceContainerLow, 28, 0, 0));
        root.setElevation(0f);
        root.setPadding(0, AndroidUtilities.dp(10), 0, AndroidUtilities.dp(20) + navBottom);

        // M3 Drag Handle
        View handle = new View(activity);
        handle.setBackground(createM3Shape((pal.outline & 0x00FFFFFF) | 0x66000000, 999, 999, 0));
        LinearLayout.LayoutParams handleLp = new LinearLayout.LayoutParams(AndroidUtilities.dp(36), AndroidUtilities.dp(4));
        handleLp.gravity = Gravity.CENTER_HORIZONTAL;
        handleLp.bottomMargin = AndroidUtilities.dp(10);
        root.addView(handle, handleLp);

        // Header
        LinearLayout header = new LinearLayout(activity);
        header.setOrientation(LinearLayout.VERTICAL);
        header.setPadding(AndroidUtilities.dp(22), AndroidUtilities.dp(4), AndroidUtilities.dp(22), AndroidUtilities.dp(8));

        TextView headerTitle = new TextView(activity);
        headerTitle.setText(isEdit
                ? (ru ? "Изменить время отписки" : "Edit unsubscribe time")
                : (ru ? "Временная подписка" : "Temporary subscription"));
        headerTitle.setTextColor(pal.onSurface);
        headerTitle.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 22);
        headerTitle.setTypeface(AndroidUtilities.bold());
        header.addView(headerTitle);

        if (title != null && !title.isEmpty()) {
            TextView subTitle = new TextView(activity);
            subTitle.setText(title);
            subTitle.setTextColor(pal.onSurfaceVariant);
            subTitle.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 14);
            subTitle.setSingleLine(true);
            subTitle.setEllipsize(TextUtils.TruncateAt.END);
            subTitle.setPadding(0, AndroidUtilities.dp(4), 0, 0);
            header.addView(subTitle);
        }
        root.addView(header);

        // Quick preset capsule chips
        final long[] presetSeconds = new long[]{
                3600L, 6L * 3600L, 86400L, 2L * 86400L, 3L * 86400L,
                7L * 86400L, 14L * 86400L, 30L * 86400L, 90L * 86400L
        };
        final String[] presetLabels = ru
                ? new String[]{"1ч", "6ч", "1д", "2д", "3д", "7д", "14д", "30д", "90д"}
                : new String[]{"1h", "6h", "1d", "2d", "3d", "7d", "14d", "30d", "90d"};

        HorizontalScrollView chipsScroll = new HorizontalScrollView(activity);
        chipsScroll.setHorizontalScrollBarEnabled(false);
        chipsScroll.setClipToPadding(false);
        chipsScroll.setPadding(AndroidUtilities.dp(16), AndroidUtilities.dp(6), AndroidUtilities.dp(16), AndroidUtilities.dp(10));

        LinearLayout chipsRow = new LinearLayout(activity);
        chipsRow.setOrientation(LinearLayout.HORIZONTAL);
        chipsScroll.addView(chipsRow);
        root.addView(chipsScroll, LayoutHelper.createLinear(-1, -2));

        final TextView[] chipViews = new TextView[presetLabels.length];
        final int[] selectedChip = new int[]{-1};

        // Base day: midnight of today in local calendar
        final Calendar todayMidnight = Calendar.getInstance();
        todayMidnight.set(Calendar.HOUR_OF_DAY, 0);
        todayMidnight.set(Calendar.MINUTE, 0);
        todayMidnight.set(Calendar.SECOND, 0);
        todayMidnight.set(Calendar.MILLISECOND, 0);
        final long todayMidnightMs = todayMidnight.getTimeInMillis();

        final int maxDays = 365;
        final SimpleDateFormat dayFmt = new SimpleDateFormat("d MMM", ru ? new Locale("ru") : Locale.US);
        final SimpleDateFormat fullFmt = new SimpleDateFormat("dd.MM.yyyy HH:mm", ru ? new Locale("ru") : Locale.US);

        final NumberPicker dayPicker = new NumberPicker(activity);
        dayPicker.setMinValue(0);
        dayPicker.setMaxValue(maxDays);
        dayPicker.setWrapSelectorWheel(false);
        dayPicker.setItemCount(5);
        dayPicker.setTextColor(pal.onSurface);
        dayPicker.setTextOffset(AndroidUtilities.dp(10));
        dayPicker.setFormatter(new NumberPicker.Formatter() {
            @Override
            public String format(int value) {
                if (value == 0) {
                    return ru ? "Сегодня" : "Today";
                }
                if (value == 1) {
                    return ru ? "Завтра" : "Tomorrow";
                }
                Calendar c = Calendar.getInstance();
                c.setTimeInMillis(todayMidnightMs + value * 86400000L);
                return dayFmt.format(c.getTime());
            }
        });

        final NumberPicker hourPicker = new NumberPicker(activity);
        hourPicker.setMinValue(0);
        hourPicker.setMaxValue(23);
        hourPicker.setAllItemsCount(24);
        hourPicker.setWrapSelectorWheel(true);
        hourPicker.setItemCount(5);
        hourPicker.setTextColor(pal.onSurface);
        hourPicker.setTextOffset(-AndroidUtilities.dp(10));
        hourPicker.setFormatter(new NumberPicker.Formatter() {
            @Override
            public String format(int value) {
                return String.format(Locale.US, "%02d", value);
            }
        });

        final NumberPicker minutePicker = new NumberPicker(activity);
        minutePicker.setMinValue(0);
        minutePicker.setMaxValue(59);
        minutePicker.setAllItemsCount(60);
        minutePicker.setWrapSelectorWheel(true);
        minutePicker.setItemCount(5);
        minutePicker.setTextColor(pal.onSurface);
        minutePicker.setTextOffset(-AndroidUtilities.dp(24));
        minutePicker.setFormatter(new NumberPicker.Formatter() {
            @Override
            public String format(int value) {
                return String.format(Locale.US, "%02d", value);
            }
        });

        // Flat tonal M3 container card for the date/time wheel pickers
        LinearLayout pickerCard = new LinearLayout(activity);
        pickerCard.setOrientation(LinearLayout.HORIZONTAL);
        pickerCard.setGravity(Gravity.CENTER_VERTICAL);
        pickerCard.setBackground(createM3Shape(pal.surfaceContainerHigh, 20, 20, 0));
        pickerCard.setElevation(0f);
        pickerCard.setPadding(AndroidUtilities.dp(10), AndroidUtilities.dp(4), AndroidUtilities.dp(10), AndroidUtilities.dp(4));

        int pickerHeightDp = 40 * 5;
        pickerCard.addView(dayPicker, LayoutHelper.createLinear(0, pickerHeightDp, 1.5f));
        pickerCard.addView(hourPicker, LayoutHelper.createLinear(0, pickerHeightDp, 0.75f));
        pickerCard.addView(minutePicker, LayoutHelper.createLinear(0, pickerHeightDp, 0.75f));
        root.addView(pickerCard, LayoutHelper.createLinear(-1, -2, 16, 2, 16, 8));

        // M3 Tonal Archive Switch Row (only for new subscriptions)
        final boolean[] archiveChecked = new boolean[]{initialArchive};
        if (!isEdit) {
            LinearLayout archiveRow = new LinearLayout(activity);
            archiveRow.setOrientation(LinearLayout.HORIZONTAL);
            archiveRow.setGravity(Gravity.CENTER_VERTICAL);
            int rowRipple = (pal.onSurface & 0x00FFFFFF) | 0x1A000000;
            archiveRow.setBackground(createM3Ripple(pal.surfaceContainerHigh, rowRipple, 20, 20, 0));
            archiveRow.setElevation(0f);
            archiveRow.setPadding(AndroidUtilities.dp(16), AndroidUtilities.dp(12), AndroidUtilities.dp(14), AndroidUtilities.dp(12));
            archiveRow.setClickable(true);
            archiveRow.setFocusable(true);

            LinearLayout textCol = new LinearLayout(activity);
            textCol.setOrientation(LinearLayout.VERTICAL);

            TextView arcTitle = new TextView(activity);
            arcTitle.setText(ru ? "Отправить в архив" : "Archive after subscribing");
            arcTitle.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 15);
            arcTitle.setTypeface(AndroidUtilities.bold());
            arcTitle.setTextColor(pal.onSurface);
            textCol.addView(arcTitle);

            TextView arcSub = new TextView(activity);
            arcSub.setText(ru ? "Скрыть канал из основного списка чатов" : "Move channel to Archive after joining");
            arcSub.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12);
            arcSub.setTextColor(pal.onSurfaceVariant);
            arcSub.setPadding(0, AndroidUtilities.dp(2), 0, 0);
            textCol.addView(arcSub);

            LinearLayout.LayoutParams textLp = new LinearLayout.LayoutParams(0, -2, 1.0f);
            textLp.rightMargin = AndroidUtilities.dp(12);
            archiveRow.addView(textCol, textLp);

            final FrameLayout switchSlot = new FrameLayout(activity);
            switchSlot.addView(createM3SwitchView(activity, pal, archiveChecked[0]));
            archiveRow.addView(switchSlot, LayoutHelper.createLinear(-2, -2));

            archiveRow.setOnClickListener(new View.OnClickListener() {
                @Override
                public void onClick(View v) {
                    v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
                    archiveChecked[0] = !archiveChecked[0];
                    switchSlot.removeAllViews();
                    switchSlot.addView(createM3SwitchView(activity, pal, archiveChecked[0]));
                }
            });

            root.addView(archiveRow, LayoutHelper.createLinear(-1, -2, 16, 4, 16, 6));
        }

        // M3 Filled Capsule CTA Button
        final TextView confirmBtn = new TextView(activity);
        confirmBtn.setGravity(Gravity.CENTER);
        confirmBtn.setAllCaps(false);
        confirmBtn.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 15);
        confirmBtn.setTypeface(AndroidUtilities.bold());
        confirmBtn.setTextColor(pal.onPrimary);
        int btnRipple = (pal.onPrimary & 0x00FFFFFF) | 0x33000000;
        confirmBtn.setBackground(createM3Ripple(pal.primary, btnRipple, 999, 999, 0));
        confirmBtn.setElevation(0f);
        confirmBtn.setClickable(true);
        confirmBtn.setFocusable(true);
        ScaleStateListAnimator.apply(confirmBtn, 0.02f, 1.2f);
        root.addView(confirmBtn, LayoutHelper.createLinear(-1, 50, 16, 10, 16, 0));

        final Runnable updateChipStyles = new Runnable() {
            @Override
            public void run() {
                int selRipple = (pal.onPrimary & 0x00FFFFFF) | 0x33000000;
                int normRipple = (pal.onSurface & 0x00FFFFFF) | 0x1A000000;
                for (int i = 0; i < chipViews.length; i++) {
                    boolean sel = (i == selectedChip[0]);
                    if (sel) {
                        chipViews[i].setBackground(createM3Ripple(pal.primary, selRipple, 999, 999, 0));
                        chipViews[i].setTextColor(pal.onPrimary);
                    } else {
                        chipViews[i].setBackground(createM3Ripple(pal.surfaceContainerHigh, normRipple, 999, 999, pal.outlineVariant));
                        chipViews[i].setTextColor(pal.onSurfaceVariant);
                    }
                }
            }
        };

        final long[] currentTargetSec = new long[]{0L};

        final Runnable syncFromPickers = new Runnable() {
            @Override
            public void run() {
                Calendar c = Calendar.getInstance();
                c.setTimeInMillis(todayMidnightMs + dayPicker.getValue() * 86400000L);
                c.set(Calendar.HOUR_OF_DAY, hourPicker.getValue());
                c.set(Calendar.MINUTE, minutePicker.getValue());
                c.set(Calendar.SECOND, 0);
                c.set(Calendar.MILLISECOND, 0);
                long targetSec = c.getTimeInMillis() / 1000L;
                currentTargetSec[0] = targetSec;

                long nowSec = System.currentTimeMillis() / 1000L;
                boolean valid = targetSec > nowSec + 30L;
                confirmBtn.setEnabled(valid);
                confirmBtn.setAlpha(valid ? 1.0f : 0.45f);

                String dateStr = fullFmt.format(new Date(targetSec * 1000L));
                if (!valid) {
                    confirmBtn.setText(ru ? "Выберите время в будущем" : "Choose a future time");
                } else if (isEdit) {
                    confirmBtn.setText((ru ? "Сохранить · " : "Save · ") + dateStr);
                } else {
                    confirmBtn.setText((ru ? "Подписаться · " : "Subscribe · ") + dateStr);
                }
            }
        };

        final boolean[] programmaticSet = new boolean[]{false};

        final Runnable setPickersToTimestamp = new Runnable() {
            @Override
            public void run() {
                long targetMs = currentTargetSec[0] * 1000L;
                Calendar c = Calendar.getInstance();
                c.setTimeInMillis(targetMs);
                Calendar midnight = (Calendar) c.clone();
                midnight.set(Calendar.HOUR_OF_DAY, 0);
                midnight.set(Calendar.MINUTE, 0);
                midnight.set(Calendar.SECOND, 0);
                midnight.set(Calendar.MILLISECOND, 0);

                int dayOffset = (int) Math.round((midnight.getTimeInMillis() - todayMidnightMs) / 86400000.0);
                if (dayOffset < 0) dayOffset = 0;
                if (dayOffset > maxDays) dayOffset = maxDays;

                programmaticSet[0] = true;
                dayPicker.setValue(dayOffset);
                hourPicker.setValue(c.get(Calendar.HOUR_OF_DAY));
                minutePicker.setValue(c.get(Calendar.MINUTE));
                programmaticSet[0] = false;
                syncFromPickers.run();
            }
        };

        for (int i = 0; i < presetLabels.length; i++) {
            final int idx = i;
            TextView chip = new TextView(activity);
            chip.setText(presetLabels[i]);
            chip.setAllCaps(false);
            chip.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 13);
            chip.setTypeface(AndroidUtilities.bold());
            chip.setGravity(Gravity.CENTER);
            chip.setPadding(AndroidUtilities.dp(15), AndroidUtilities.dp(8), AndroidUtilities.dp(15), AndroidUtilities.dp(8));
            chip.setClickable(true);
            chip.setFocusable(true);
            ScaleStateListAnimator.apply(chip, 0.04f, 1.2f);
            chip.setOnClickListener(new View.OnClickListener() {
                @Override
                public void onClick(View v) {
                    v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
                    selectedChip[0] = idx;
                    updateChipStyles.run();
                    currentTargetSec[0] = (System.currentTimeMillis() / 1000L) + presetSeconds[idx];
                    setPickersToTimestamp.run();
                }
            });
            chipViews[i] = chip;
            chipsRow.addView(chip, LayoutHelper.createLinear(-2, -2, 0, 0, 8, 0));
        }

        NumberPicker.OnValueChangeListener pickerListener = new NumberPicker.OnValueChangeListener() {
            @Override
            public void onValueChange(NumberPicker picker, int oldVal, int newVal) {
                if (!programmaticSet[0]) {
                    selectedChip[0] = -1;
                    updateChipStyles.run();
                }
                syncFromPickers.run();
            }
        };
        dayPicker.setOnValueChangedListener(pickerListener);
        hourPicker.setOnValueChangedListener(pickerListener);
        minutePicker.setOnValueChangedListener(pickerListener);

        long nowSec = System.currentTimeMillis() / 1000L;
        if (initialLeaveAt > nowSec + 60L) {
            currentTargetSec[0] = initialLeaveAt;
            selectedChip[0] = -1;
        } else {
            selectedChip[0] = 5; // 7d default
            currentTargetSec[0] = nowSec + presetSeconds[5];
        }
        updateChipStyles.run();
        setPickersToTimestamp.run();

        sheet.setCustomView(root);

        confirmBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                long target = currentTargetSec[0];
                if (target <= (System.currentTimeMillis() / 1000L) + 30L) {
                    return;
                }
                v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
                lastResultLeaveAt = target;
                lastResultArchive = archiveChecked[0];
                lastResultConfirmed = true;
                sheet.dismiss();
                if (onConfirm != null) {
                    onConfirm.run();
                }
            }
        });

        sheet.show();
    }

    // ---------------------------------------------------------------
    // Material Design 3 Channel Actions BottomSheet
    // ---------------------------------------------------------------

    public static void pyShowItemActionsSheet(
            final Activity activity,
            final String title,
            final String subtitle,
            final String remainingText,
            final int urgencyLevel,
            final Runnable onSelect
    ) {
        if (activity == null) {
            return;
        }
        lastActionChoice = -1;
        final boolean ru = isRuLocale();
        final M3Palette pal = M3Palette.resolve(activity);

        final BottomSheet sheet = new BottomSheet(activity, false);
        sheet.setApplyBottomPadding(false);
        try {
            sheet.setBackgroundColor(pal.surfaceContainerLow);
        } catch (Throwable ignored) {}
        try {
            sheet.fixNavigationBar(pal.surfaceContainerLow);
        } catch (Throwable ignored) {}

        int navBottom = getNavBottomInset();

        LinearLayout root = new LinearLayout(activity);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackground(createM3Shape(pal.surfaceContainerLow, 28, 0, 0));
        root.setElevation(0f);
        root.setPadding(0, AndroidUtilities.dp(10), 0, AndroidUtilities.dp(20) + navBottom);

        // M3 Drag Handle
        View handle = new View(activity);
        handle.setBackground(createM3Shape((pal.outline & 0x00FFFFFF) | 0x66000000, 999, 999, 0));
        LinearLayout.LayoutParams handleLp = new LinearLayout.LayoutParams(AndroidUtilities.dp(36), AndroidUtilities.dp(4));
        handleLp.gravity = Gravity.CENTER_HORIZONTAL;
        handleLp.bottomMargin = AndroidUtilities.dp(12);
        root.addView(handle, handleLp);

        // Channel Summary Card
        LinearLayout headerCard = new LinearLayout(activity);
        headerCard.setOrientation(LinearLayout.HORIZONTAL);
        headerCard.setGravity(Gravity.CENTER_VERTICAL);
        headerCard.setBackground(createM3Shape(pal.surfaceContainerHigh, 20, 20, 0));
        headerCard.setElevation(0f);
        headerCard.setPadding(AndroidUtilities.dp(16), AndroidUtilities.dp(14), AndroidUtilities.dp(16), AndroidUtilities.dp(14));

        LinearLayout infoCol = new LinearLayout(activity);
        infoCol.setOrientation(LinearLayout.VERTICAL);

        TextView titleTv = new TextView(activity);
        titleTv.setText(title != null && !title.isEmpty() ? title : (ru ? "Канал" : "Channel"));
        titleTv.setTextColor(pal.onSurface);
        titleTv.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 17);
        titleTv.setTypeface(AndroidUtilities.bold());
        titleTv.setMaxLines(2);
        titleTv.setEllipsize(TextUtils.TruncateAt.END);
        infoCol.addView(titleTv);

        if (subtitle != null && !subtitle.isEmpty()) {
            TextView subTv = new TextView(activity);
            subTv.setText(subtitle);
            subTv.setTextColor(pal.onSurfaceVariant);
            subTv.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 13);
            subTv.setSingleLine(true);
            subTv.setEllipsize(TextUtils.TruncateAt.END);
            subTv.setPadding(0, AndroidUtilities.dp(3), 0, 0);
            infoCol.addView(subTv);
        }

        LinearLayout.LayoutParams infoLp = new LinearLayout.LayoutParams(0, -2, 1.0f);
        infoLp.rightMargin = AndroidUtilities.dp(10);
        headerCard.addView(infoCol, infoLp);

        if (remainingText != null && !remainingText.isEmpty()) {
            int badgeFg;
            int badgeBg;
            if (urgencyLevel <= 0) {
                badgeFg = pal.urgentFg;
                badgeBg = pal.urgentBg;
            } else if (urgencyLevel == 1) {
                badgeFg = pal.soonFg;
                badgeBg = pal.soonBg;
            } else {
                badgeFg = pal.normalFg;
                badgeBg = pal.normalBg;
            }
            TextView remPill = new TextView(activity);
            remPill.setText(remainingText);
            remPill.setTextColor(badgeFg);
            remPill.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12);
            remPill.setTypeface(AndroidUtilities.bold());
            remPill.setBackground(createM3Shape(badgeBg, 999, 999, 0));
            remPill.setPadding(AndroidUtilities.dp(12), AndroidUtilities.dp(6), AndroidUtilities.dp(12), AndroidUtilities.dp(6));
            headerCard.addView(remPill, LayoutHelper.createLinear(-2, -2));
        }

        root.addView(headerCard, LayoutHelper.createLinear(-1, -2, 16, 0, 16, 12));

        // Segmented M3 Action List (20dp outer corners, 6dp inner corners, 2dp gap)
        final int[] actionIds = new int[]{0, 1, 3, 2};
        final String[] actionTitles = ru
                ? new String[]{"Открыть канал", "Изменить время отписки", "Удалить из списка", "Отписаться и удалить"}
                : new String[]{"Open channel", "Edit unsubscribe time", "Remove from list", "Unsubscribe and remove"};
        final String[] actionSubtitles = ru
                ? new String[]{
                        "Перейти к сообщениям канала",
                        "Выбрать новую дату и время",
                        "Остаться подписанным без таймера",
                        "Покинуть канал прямо сейчас"
                }
                : new String[]{
                        "Go to channel chat",
                        "Pick a new date and time",
                        "Stay subscribed without timer",
                        "Leave the channel immediately"
                };

        int rowRipple = (pal.onSurface & 0x00FFFFFF) | 0x1A000000;
        int errRipple = (pal.onErrorContainer & 0x00FFFFFF) | 0x22000000;

        for (int i = 0; i < actionIds.length; i++) {
            final int choice = actionIds[i];
            boolean isDestructive = (choice == 2);
            float topR = (i == 0) ? 20f : 6f;
            float botR = (i == actionIds.length - 1) ? 20f : 6f;

            LinearLayout row = new LinearLayout(activity);
            row.setOrientation(LinearLayout.VERTICAL);
            row.setBackground(createM3Ripple(
                    isDestructive ? pal.errorContainer : pal.surfaceContainerHigh,
                    isDestructive ? errRipple : rowRipple,
                    topR, botR, 0
            ));
            row.setElevation(0f);
            row.setPadding(AndroidUtilities.dp(16), AndroidUtilities.dp(13), AndroidUtilities.dp(16), AndroidUtilities.dp(13));
            row.setClickable(true);
            row.setFocusable(true);

            TextView aTitle = new TextView(activity);
            aTitle.setText(actionTitles[i]);
            aTitle.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 15);
            aTitle.setTypeface(AndroidUtilities.bold());
            aTitle.setTextColor(isDestructive ? pal.onErrorContainer : pal.onSurface);
            row.addView(aTitle);

            TextView aSub = new TextView(activity);
            aSub.setText(actionSubtitles[i]);
            aSub.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12);
            aSub.setTextColor(isDestructive
                    ? ((pal.onErrorContainer & 0x00FFFFFF) | 0xB8000000)
                    : pal.onSurfaceVariant);
            aSub.setPadding(0, AndroidUtilities.dp(2), 0, 0);
            row.addView(aSub);

            row.setOnClickListener(new View.OnClickListener() {
                @Override
                public void onClick(View v) {
                    v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
                    lastActionChoice = choice;
                    sheet.dismiss();
                    if (onSelect != null) {
                        onSelect.run();
                    }
                }
            });

            int topMargin = (i == 0) ? 0 : 2;
            root.addView(row, LayoutHelper.createLinear(-1, -2, 16, topMargin, 16, 0));
        }

        // M3 Tonal Cancel Capsule Button
        TextView cancelBtn = new TextView(activity);
        cancelBtn.setText(ru ? "Отмена" : "Cancel");
        cancelBtn.setAllCaps(false);
        cancelBtn.setGravity(Gravity.CENTER);
        cancelBtn.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 14);
        cancelBtn.setTypeface(AndroidUtilities.bold());
        cancelBtn.setTextColor(pal.onSecondaryContainer);
        int cancelRipple = (pal.onSecondaryContainer & 0x00FFFFFF) | 0x22000000;
        cancelBtn.setBackground(createM3Ripple(pal.secondaryContainer, cancelRipple, 999, 999, 0));
        cancelBtn.setElevation(0f);
        cancelBtn.setClickable(true);
        cancelBtn.setFocusable(true);
        cancelBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                v.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP);
                sheet.dismiss();
            }
        });
        root.addView(cancelBtn, LayoutHelper.createLinear(-1, 46, 16, 12, 16, 0));

        sheet.setCustomView(root);
        sheet.show();
    }
}
