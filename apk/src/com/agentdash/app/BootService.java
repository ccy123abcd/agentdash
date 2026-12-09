package com.agentdash.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.os.Build;
import android.os.IBinder;
import android.util.Log;

/**
 * v0.48：开机自启的「跳板」服务。
 *
 * 为什么不直接用 MicService 拉起：
 * Android 14（targetSdk 34）禁止**后台启动**的 microphone / camera 类型前台服务
 * 访问麦克风/摄像头——BOOT_COMPLETED 和 PACKAGE_REPLACED 都算后台启动。
 * v0.47 用 MicService 当跳板，结果开机后服务在跑、数据在流，但全是 0 电平静音
 * （实测 /api/mic/status: on=true, frames 增长, level=0.0）。
 *
 * 正确链路：
 *   BootReceiver → BootService（dataSync 类型，不受 while-in-use 限制）
 *                → startActivity(MainActivity)
 *                → MainActivity 到前台 → autoStartMic()
 *                → MicService 由**前台应用**启动 → 麦克风权限正常
 *
 * 本服务只活几秒，拉起 Activity 后立即 stopSelf。
 */
public class BootService extends Service {
    private static final String TAG = "AgentDashBoot";
    // v1.55：换 channel id 而不是只改 importance —— Android 对已存在的渠道
    // 忽略重要性修改（除非卸载重装），换新 id 才能让 MIN → LOW 真正生效。
    private static final String CH = "agentdash_boot2";
    private static final int NID = 3240;

    @Override
    public IBinder onBind(Intent i) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        startNote();
        try {
            Intent a = new Intent(this, MainActivity.class);
            a.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(a);
            Log.i(TAG, "boot -> MainActivity launched");
        } catch (Exception e) {
            Log.w(TAG, "boot -> launch activity failed: " + e);
        }
        stopSelf();
        return START_NOT_STICKY;
    }

    private void startNote() {
        try {
            NotificationManager nm =
                    (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            if (Build.VERSION.SDK_INT >= 26) {
                nm.createNotificationChannel(new NotificationChannel(
                        CH, "开机启动", NotificationManager.IMPORTANCE_LOW));
            }
            Notification.Builder b = Build.VERSION.SDK_INT >= 26
                    ? new Notification.Builder(this, CH)
                    : new Notification.Builder(this);
            b.setContentTitle("AgentDash")
                    .setContentText("正在启动看板")
                    .setSmallIcon(android.R.drawable.ic_menu_view);
            startForeground(NID, b.build());
        } catch (Exception e) {
            Log.w(TAG, "startForeground failed: " + e);
        }
    }
}
