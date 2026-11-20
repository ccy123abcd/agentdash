package com.zombieold.agentdash;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.util.Log;

/**
 * v0.47/v0.48：开机自启。
 *
 * 手机重启后把看板 App 拉起来，实现「电脑开着、手机开着就自动连」。
 *
 * ⚠️ v0.48 修正（v0.47 的 bug）：只处理 BOOT_COMPLETED，且只启动
 * BootService（dataSync 型）。不再做两件事：
 *   · 处理 MY_PACKAGE_REPLACED —— 装个 APK 就把麦克风服务拉起来，
 *     用户还没打开 App 就先推流；
 *   · 直接启动 MicService —— microphone 型前台服务从后台启动会被
 *     Android 14 禁止访问麦克风（实测录到全 0 静音，level=0.0）。
 * 改由 BootService 拉起 MainActivity，麦克风交给前台的 Activity 启动。
 */
public class BootReceiver extends BroadcastReceiver {
    public static final String TAG = "AgentDashBoot";
    public static final String EXTRA_FROM_BOOT = "from_boot";

    @Override
    public void onReceive(Context c, Intent i) {
        String a = i == null ? null : i.getAction();
        if (!Intent.ACTION_BOOT_COMPLETED.equals(a)) {
            return;
        }
        Log.i(TAG, "boot received");
        try {
            Intent m = new Intent(c, BootService.class);
            m.putExtra(EXTRA_FROM_BOOT, true);
            if (Build.VERSION.SDK_INT >= 26) {
                c.startForegroundService(m);
            } else {
                c.startService(m);
            }
        } catch (Exception e) {
            Log.w(TAG, "start boot service failed: " + e);
        }
    }
}
