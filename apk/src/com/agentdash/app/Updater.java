package com.agentdash.app;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;
import java.util.Locale;

/**
 * v1.10：APK 侧载自更新。
 *
 * 只从用户已配对的电脑（本机 8865）取 /api/apk/latest 与 /api/apk/download，
 * 不访问外网、不装任何来路不明的包；下载后先比 SHA-256 再拉起系统安装器。
 * 检查失败一律静默跳过，绝不影响看板/麦克风主链路。
 */
public final class Updater {
    private static final String PREF = "agentdash";
    private static final String KEY_LAST_CHECK = "apk_last_check";
    private static final long CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000L;
    private static final String FILE_NAME = "agent-dash-update.apk";
    private static volatile boolean busy = false;

    private Updater() { }

    /** 在 onResume 里调；后台线程执行，6 小时内最多查一次。 */
    public static void check(final Context c, final String baseUrl) {
        // v1.48：Play 版由 Google Play 管更新，应用不许自己下包安装 ——
        // 清单里已没有 REQUEST_INSTALL_PACKAGES，这条链路在 Play 版直接不启动，
        // 连电脑端的 /api/apk/latest 都不问。网站 APK 仍照旧。
        if (BuildFlags.PLAY) return;
        if (c == null || busy) return;
        SharedPreferences sp = c.getSharedPreferences(PREF, Context.MODE_PRIVATE);
        long last = sp.getLong(KEY_LAST_CHECK, 0L);
        long now = System.currentTimeMillis();
        if (now - last < CHECK_INTERVAL_MS) return;
        sp.edit().putLong(KEY_LAST_CHECK, now).apply();
        busy = true;
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    int have = versionCode(c);
                    JSONObject j = getJson(baseUrl + "/api/apk/latest");
                    int remote = j.getInt("versionCode");
                    String sha = j.getString("sha256");
                    String ver = j.optString("versionName", "");
                    if (remote <= have) return;
                    String url = j.optString("download_url", "");
                    if (url == null || url.length() == 0) {
                        url = baseUrl + "/api/apk/download";
                    }
                    final File apk = download(url, sha);
                    if (apk != null) {
                        new Handler(Looper.getMainLooper()).post(new Runnable() {
                            @Override public void run() { install(c, apk); }
                        });
                    }
                } catch (Throwable ignored) {
                    // 离线 / 电脑端旧版没这个接口 → 正常跳过，不打扰用户
                } finally {
                    busy = false;
                }
            }
        }, "agentdash-apk-update").start();
    }

    private static int versionCode(Context c) {
        try {
            PackageInfo p = c.getPackageManager().getPackageInfo(c.getPackageName(), 0);
            return p.versionCode;
        } catch (Throwable t) {
            return 0;
        }
    }

    private static JSONObject getJson(String url) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        conn.setConnectTimeout(3500);
        conn.setReadTimeout(3500);
        conn.setRequestMethod("GET");
        conn.setRequestProperty("Accept", "application/json");
        try {
            int code = conn.getResponseCode();
            if (code != 200) throw new IllegalStateException("http " + code);
            byte[] b = readAll(conn.getInputStream(), 64 * 1024);
            return new JSONObject(new String(b, "UTF-8"));
        } finally {
            conn.disconnect();
        }
    }

    private static File download(String url, String expectSha) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        conn.setConnectTimeout(6000);
        conn.setReadTimeout(10000);
        conn.setRequestMethod("GET");
        // 明确不要 gzip：服务端对 APK 二进制已关闭压缩，这里写上更保险
        conn.setRequestProperty("Accept-Encoding", "identity");
        try {
            int code = conn.getResponseCode();
            if (code != 200) throw new IllegalStateException("http " + code);
            byte[] b = readAll(conn.getInputStream(), 24 * 1024 * 1024);
            String got = sha256(b);
            if (expectSha != null && expectSha.length() > 0
                    && !got.equalsIgnoreCase(expectSha)) {
                throw new IllegalStateException("sha256 mismatch");
            }
            File dst = new File(cacheDir, FILE_NAME);
            FileOutputStream out = new FileOutputStream(dst);
            try {
                out.write(b);
                out.flush();
            } finally {
                out.close();
            }
            return dst;
        } finally {
            conn.disconnect();
        }
    }

    /** 由 MainActivity 在 onCreate 里注入，避免在静态方法里持有 Activity。 */
    private static File cacheDir = null;

    public static void init(Context c) {
        cacheDir = c.getCacheDir();
    }

    private static byte[] readAll(InputStream in, int limit) throws Exception {
        java.io.ByteArrayOutputStream bos = new java.io.ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        int total = 0;
        while ((n = in.read(buf)) > 0) {
            total += n;
            if (total > limit) throw new IllegalStateException("too large");
            bos.write(buf, 0, n);
        }
        return bos.toByteArray();
    }

    private static String sha256(byte[] b) throws Exception {
        byte[] d = MessageDigest.getInstance("SHA-256").digest(b);
        StringBuilder sb = new StringBuilder(d.length * 2);
        for (byte x : d) sb.append(String.format(Locale.US, "%02x", x & 0xff));
        return sb.toString();
    }

    private static void install(Context c, File apk) {
        try {
            Uri uri;
            if (Build.VERSION.SDK_INT >= 24) {
                // 自写的最小 FileProvider（不引 AndroidX，保持零依赖构建）
                uri = Uri.parse("content://" + c.getPackageName()
                        + ".fileprovider/" + apk.getName());
            } else {
                uri = Uri.fromFile(apk);
            }
            if (Build.VERSION.SDK_INT >= 26
                    && !c.getPackageManager().canRequestPackageInstalls()) {
                Toast.makeText(c, "请允许 AgentDash 安装未知应用，然后再次打开即可更新",
                        Toast.LENGTH_LONG).show();
                Intent s = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:" + c.getPackageName()));
                s.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                c.startActivity(s);
                return;
            }
            Intent i = new Intent(Intent.ACTION_INSTALL_PACKAGE);
            i.setDataAndType(uri, "application/vnd.android.package-archive");
            i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            i.putExtra(Intent.EXTRA_NOT_UNKNOWN_SOURCE, true);
            c.startActivity(i);
            if (c instanceof Activity) ((Activity) c).finish();
        } catch (Throwable t) {
            Toast.makeText(c, "更新包下载完成，但系统拒绝拉起安装：" + t.getMessage(),
                    Toast.LENGTH_LONG).show();
        }
    }
}
