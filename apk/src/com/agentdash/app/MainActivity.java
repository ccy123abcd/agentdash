package com.agentdash.app;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.graphics.drawable.ColorDrawable;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.media.AudioAttributes;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.util.Log;
import android.view.KeyEvent;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.Locale;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/**
 * AGENT 看板 —— 极简 WebView 套壳
 *
 * 做五件事：
 *   1. 全屏沉浸（系统栏彻底隐藏，不留手势条区域）
 *   2. 锁横屏（清单里 screenOrientation=landscape）
 *   3. 前台常亮（FLAG_KEEP_SCREEN_ON，退后台即清）
 *   4. 自动找电脑（UDP 广播，电脑换 IP 也不用重新打包）
 *   5. 连不上时显示提示页，不白屏
 */
public class MainActivity extends Activity {

    private static final int PORT = 8865;
    private static final int DISCOVER_PORT = 8866;
    // v0.44：APK 不再内置「所有电脑通用」的 token。电脑端首次启动会生成
    // 每机唯一的随机 token，手机连上 8865 后走 /api/pair 取一次，按电脑地址缓存。
    // 下面这枚只在「旧版电脑端（没有 /api/pair，返回 404）」时兜底；
    // v0.44+ 电脑端永远不用它鉴权，从 APK 里抠出来也连不上任何新机器。
    // v1.10：旧出厂 token 不再硬编码进包（红线：真实 token 不许进包）。
    private static final String LEGACY_TOKEN = "PLACEHOLDER_NOT_A_REAL_TOKEN";
    private static final String KEY_TOKEN = "token_";

    private static final String PREF = "agentdash";
    private static final String KEY_IP = "last_ip";
    /** v1.70：上次走 USB 网络共享时连上的电脑地址，UDP 广播不通时 TCP 兜底优先试它。 */
    private static final String KEY_USB_IP = "last_usb_ip";
    /** v0.27：是否成功连上过电脑端。从没连上过 → 显示「还差电脑端」引导页；
     *  连过又断 → 才是真网络问题，显示原来的「正在寻找电脑」。 */
    private static final String KEY_EVER = "ever_connected";

    /** v0.27：官网下载页。改域名必须同时改这两处，并重生成两张二维码 PNG。 */
    private static final String URL_ZH = "https://aivaultpro.com/zh/agentdash";
    private static final String URL_EN = "https://aivaultpro.com/agentdash";
    /** 构建期用 segno 生成的静态二维码（dashboard/qr_zh.png / qr_en.png），
     *  内联成 base64，连不上任何网络时也能显示。 */
    private static final String QR_ZH = "iVBORw0KGgoAAAANSUhEUgAAAMYAAADGAQAAAACh4MLwAAABQ0lEQVR42u1YQQ7DIAyL1gfwJL7Ok3hApMxxgJ46aZfJhyE0teNiEcd2avGw3P4nH0+mYV0R1sKsX7Pnu3V/2dP61QmwdWC8JuANbLwCJ35FsJ3r8paoEqcYNmzU100PG8oK9rWhhi35FgO9EKCcFt/Yp7OfLdSntQpYpIwsdRHSkM6HAcpVfWXuDZCgvQnM2A5K2ILWMEpMnGUVqSnAOJ7auj10hwq2xbEoXzAWVEdDrljK5lSPFBCTwXY0jfSj6av0Avm27WAnJRFsRulIPGyHop9ITekLZV49cRblVHoBl5ZNSiXJnKmTLVefMvS6mJ9WZqNVjVtGhHLIGmcq/crcmx0zvXOvVEaqxFt8mzq+UPPCjm38UwxbJaUs6PJWsTmL40wGEpVsufmWTZGGFTXaSM1ZZRDe1mcHIX37f8n67uQNCnnamjFso00AAAAASUVORK5CYII=";
    private static final String QR_EN = "iVBORw0KGgoAAAANSUhEUgAAAMYAAADGAQAAAACh4MLwAAABQ0lEQVR42u1YQQ7DIAyzxgN4El/nSX0AUubEtDt10i6TD0WIwbhYieOYIm7GwnPz9eYAR+PaY3Fi5BljvXA3/nVDbIMYG2H2uQDt+acJNkapxWQAm/a1ccIWmdlg6PywEUzm1C5uyTEirELg0YlvqtNxTaM6veSkzx00HS2wzfzpWQtJuTOzJnHbhdCnEupVp32iijRzKvqZ5FRR2hI34mpeHjlVnYp4XFdyzyWnLVQC0Mq0Lh9sB5RQYiv62WhIadoqvW21d4pbcoxpRclI6e5Ed4lbKm0JrxTYylsSkpzbxTcbfZM7QilweXJ1LhNs279Fci/7woCN9oYM29aTUQi9/FvZpJCS+OhbWRHUi3BUx4cP3/YbYdtLyM5ZvWXUvM6uavXOKr3N6RU3Wd8P8Yz4JqM7zydD7O7v9M56vmT9cvMGyibOpgeSDckAAAAASUVORK5CYII=";
    /** 设置页「麦克风自动开启」，由页面的 setMicAutoStart() 写进来，默认开 */
    private static final String KEY_MIC_AUTO = "mic_auto_start";
    /** v1.46：设置页「屏幕常亮」，由页面的 setKeepScreenOn() 写进来，默认开。
     *  开 = App 在前台时加 FLAG_KEEP_SCREEN_ON（原行为）；关 = 跟随系统自动熄屏。 */
    private static final String KEY_KEEP_ON = "keep_screen_on";

    /** 第一次装、还没记过地址时的占位地址。连不上会自动广播搜，所以写错也没关系。
     *  ⚠️ **这里只能写通用占位（路由器网关），绝不能写开发机自己的内网 IP。**
     *  v1.31 之前这里写的是开发机的真实 WLAN 地址，跟着 APK 发到了每一个用户手上 ——
     *  APK 里的常量是编译进 dex 的，改不回来，只能靠这一行注释挡住下一个人。 */
    private static final String FALLBACK_IP = "192.168.1.1";

    /** USB 网络共享兜底：广播不通时直接 TCP 试这些地址（手机自己当网关）。
     *  ⚠️ **保持为空**：候选地址由 candidateIps() 从各网卡推（同网段 `.1` / `.168`）+ UDP 广播得出。
     *  原来写死的是开发机的 RNDIS 地址，既连不上（换网络就失效），又把开发者的网络信息打进包里。 */
    private static final String[] USB_FALLBACK = {};

    private WebView web;
    private final Handler handler = new Handler(Looper.getMainLooper());

    private String base;            // http://ip:port
    private boolean retrying = false;
    private boolean discovering = false;
    private boolean offlineShown = false;
    // v1.59：电脑离线时主动放掉常亮，让手机按系统 30 秒自动熄屏省电。
    // 只影响屏幕：MicService/CamService 的前台服务与 PARTIAL_WAKE_LOCK 是设计特性，不动。
    // v1.59：**不再有常驻轮询**。状态由页面现有的 3 秒 tick 桥接 + 解锁时一次性探活驱动。
    private volatile boolean pcOffline = false;
    private boolean preferring = false;
    // v1.71：电脑刚开机时 RNDIS 网卡比 WiFi 晚十几秒才通，单次 preferUsb 发现 WiFi 就返回，
    // 之后又没有事件触发 → 手机一直挂在 WiFi（用户 2026-12-24 开机后复现）。
    // USB 共享网卡在、但 discover 拿到的还不是 USB 地址时，后台有限重试几次；
    // 已是 USB 地址 / 没开 USB 共享 / 电脑不可达立刻退出，不是常驻轮询。
    private static final int USB_PREFER_TRIES = 10;
    private static final int USB_PREFER_GAP_MS = 3000;
    // v0.26：首屏加载超时兜底。开机后 USB 网络共享还没起来时，
    // WebView 会一直停在纯黑空白、不回调 onReceivedError，得自己计时给提示页。
    private boolean pageLoaded = false;
    private Runnable loadTimeout = null;

    // ---- v1.62：自愈链路（手机硬重启 / USB 共享换网段后自动连回）---------------
    // 诊断结论（2026-12-11，LABOR t_c040941ec50e，证据见 CHANGELOG v1.62）：
    //   ① USB 共享每开一次就换一个 10.x/24 随机网段 → 缓存 last_ip 必然过期；
    //   ② 开机约 40 秒就 onResume，此刻 rndis0 常常还没拿到地址；
    //   ③ RNDIS 不在 ConnectivityManager 的 Network 列表里（dumpsys connectivity
    //      只有 wlan0），所以 registerNetworkCallback(INTERNET) 永远不为它触发；
    //   ④ 原来「重连」只有一条链：load 失败 → discover → 失败 → load …，而
    //      discovering 只在 discover() 的两个分支里清 —— 中间抛 Error（开机内存紧张
    //      时真会发生）就永久卡在 true，之后所有重连都被挡掉，只能重开 App。
    // 修法：重连收成**唯一入口**（reconnectAsync），标志在 finally 里必清；失败按
    // 有限退避重试（2/4/8/15/30/45/60/60s，用完只等事件）；补上 RNDIS 唯一可用的事件源
    // （USB 共享系统广播）+ 离线页可点重试。连上即清零 —— 熄屏且已连接时依然
    // 零定时器，v1.59 的省电结论不变。
    private static final String TAG_NET = "AgentDashNet";
    private static final int[] HEAL_DELAYS = {2000, 4000, 8000, 15000, 30000, 45000, 60000, 60000};
    private volatile boolean connected = false;   // 页面真的加载成功（不是「发现到」）
    private boolean loadFailed = false;           // 本轮 load 已报错 → onPageFinished 别当成功
    private int healAttempt = 0;
    private Runnable healRunnable = null;
    private Runnable verifyRunnable = null;
    private BroadcastReceiver tetherRx = null;

    // ---- v0.06：AI 事件 TTS 播报（APP 前台才播）--------------------------------
    private boolean ttsForeground = false;       // onResume / onPause 控制
    private TextToSpeech tts = null;
    private boolean ttsReady = false;
    private boolean ttsBusy = false;
    private String activeUtteranceId = null;
    private int speechSeq = 0;
    private final ArrayDeque<String> speechQueue = new ArrayDeque<String>();
    private String lastQueuedText = "";
    private long lastQueuedAt = 0L;
    private final Runnable releaseMicGate = new Runnable() {
        @Override
        public void run() {
            MicService.setTtsSpeaking(false);
            Log.i("AgentDashTts", "mic gate released");
        }
    };

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        requestWindowFeature(Window.FEATURE_NO_TITLE);
        // v1.46：按「屏幕常亮」偏好决定，默认开（原行为）
        applyKeepScreenFlag("onCreate");
        hideSystemUi();
        // v1.29：横屏沉浸式下，WebView 的布局视口比窗口矮约 10dp（系统手势条区域），
        // 窗口默认黑底 → 页面底部露出一条黑边，用户报「APP 没占满手机」。
        // 把窗口底色设成看板背景色 #060709，这条区域与页面融为一体。
        getWindow().setBackgroundDrawable(new ColorDrawable(0xFF060709));

        SharedPreferences sp = getSharedPreferences(PREF, MODE_PRIVATE);
        String ip = sp.getString(KEY_IP, FALLBACK_IP);
        base = "http://" + ip + ":" + PORT;

        web = new WebView(this);
        web.setBackgroundColor(0xFF060709);   // v1.29：与页面 --bg 一致，加载瞬间不闪色差
        // v1.32：关掉系统默认的「焦点高亮框」。用键盘 / 遥控器 / adb input 操作时，
        // WebView 会拿到 View 级焦点，系统就在**整个 WebView 外圈**画一圈绿色边框
        // （用户报「APP 多了个绿色边框」）。触屏用户看不到，但插了键盘就会看到，
        // 属于不该有的视觉噪音 —— 页面自己已经有完整的焦点样式。
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            web.setDefaultFocusHighlightEnabled(false);
        }
        Updater.init(this);   // v1.10：APK 自更新下载的落脚点

        WebSettings s = web.getSettings();
        // v1.10：UA 里带上 APK 版本 + 协议版本；电脑端对不匹配的 APK 直接
        // 返回「需要更新」页并拒绝媒体接口，不再让用户对着「连上没声音」猜。
        // 老版电脑端不认识这段 UA，照旧工作，不影响 v1.09 及以前的客户端。
        try {
            String apkVer = getPackageManager()
                    .getPackageInfo(getPackageName(), 0).versionName;
            if (apkVer == null || apkVer.length() == 0) apkVer = "1.10";
            // v1.30：Play 版构建变体多带一个 play/1 标记，电脑端据此摘掉站外付费入口。
            // 普通版不带，行为与之前完全一致（服务端只认这个标记，不靠改两份代码）。
            s.setUserAgentString(s.getUserAgentString()
                    + " AgentDashAndroid/" + apkVer + " proto/1"
                    + (BuildFlags.PLAY ? " play/1" : ""));
        } catch (Throwable ignored) {
        }
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setUseWideViewPort(true);
        s.setLoadWithOverviewMode(true);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        if (Build.VERSION.SDK_INT >= 21) {
            s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        }

        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView v, String url) {
                retrying = false;
                // v1.62：失败的主框架也会回调 onPageFinished（url 还是那个 http 地址）。
                // 以前这里无条件当成功 → pageLoaded=true 杀掉超时、offlineShown 被清、
                // 还把 ever_connected 置真，重连链就这么断在半路。
                if (url != null && url.startsWith("http") && !loadFailed) {
                    pageLoaded = true;      // v0.26：取消首屏超时，别再弹提示页
                    if (loadTimeout != null) handler.removeCallbacks(loadTimeout);
                    offlineShown = false;   // 真的连上了，下次失败可以再显示提示页
                    markConnected("page-finished");
                    getSharedPreferences(PREF, MODE_PRIVATE)
                            .edit().putBoolean(KEY_EVER, true).apply();
                }
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                return openExternal(req.getUrl().toString());
            }

            @Override
            @SuppressWarnings("deprecation")
            public boolean shouldOverrideUrlLoading(WebView v, String url) {
                return openExternal(url);
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
                if (Build.VERSION.SDK_INT >= 23 && req.isForMainFrame()) {
                    loadFailed = true;      // v1.62：让随后的 onPageFinished 别当成功
                    onLoadFailed();
                }
            }

            @Override
            @SuppressWarnings("deprecation")
            public void onReceivedError(WebView v, int code, String desc, String failingUrl) {
                if (Build.VERSION.SDK_INT < 23) {
                    loadFailed = true;
                    onLoadFailed();
                }
            }
        });

        web.setWebChromeClient(new WebChromeClient());
        // 页面轮询失败会回调 AgentDash.offline()，让 App 重新找电脑
        web.addJavascriptInterface(new Bridge(), "AgentDash");
        setContentView(web);
        load();
        preferUsbAsync();      // 页面先出来，后台再按 USB 优先换个更稳的地址
        initTts();             // v0.06：本地 TTS 引擎异步初始化，不阻塞页面

        // 麦克风跟着 App 一起开：打开看板就开始采集，不用再点一次
        handler.postDelayed(new Runnable() {
            @Override
            public void run() {
                autoStartMic();
            }
        }, 1200);

        registerNetworkCallback();
        // v1.62：退避重试的两个定时器在这里建好（只 postDelayed，不循环）
        healRunnable = new Runnable() {
            @Override
            public void run() {
                if (!connected && !discovering) reconnectAsync();
            }
        };
        verifyRunnable = new Runnable() {
            @Override
            public void run() {
                // 「发现到地址」不等于「页面能开」：token / 端口 / 服务重启中都会
                // 让 load 失败。6 秒还没真连上就继续排下一轮。
                if (!connected) scheduleHeal();
            }
        };
        registerTetherReceiver();
        // v1.59：这里**不启动任何周期性探活**。页面 tick 负责在线判定，
        // onResume 负责点亮手机时的一次性确认，熄屏后手机端零新增开销。
        // v1.62：唯一新增的定时器是「未连接时」的有限退避（最多 8 次≈3.7 分钟），
        // 连上即清零；熄屏且已连接时仍然零定时器。
    }

    // ---- v0.47：网络恢复立即重连 --------------------------------------------
    // 电脑休眠 / 手机重启 / WiFi 重连后，网络接口要几十秒才起来。
    // 原来只能等页面轮询失败（2s+）再 find，慢且偶尔卡死在旧地址。
    // 这里在网络重新可用时直接强制重新发现，做到「两头开着就自动连」。
    private ConnectivityManager.NetworkCallback netCb = null;

    private void registerNetworkCallback() {
        if (netCb != null) return;
        try {
            final ConnectivityManager cm =
                    (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
            if (cm == null) return;
            NetworkRequest req = new NetworkRequest.Builder()
                    .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                    .build();
            netCb = new ConnectivityManager.NetworkCallback() {
                @Override
                public void onAvailable(Network n) {
                    handler.postDelayed(new Runnable() {
                        @Override
                        public void run() {
                            // 网络刚起来时 IP 未必立刻可 ping，稍等再重新发现。
                            // v1.62：必须走 reconnectAsync（后台线程 + 统一收尾），
                            // 直接在 UI 线程调 discover() 会卡 4 秒。
                            Log.i(TAG_NET, "network available");
                            healAttempt = 0;
                            if (!discovering) reconnectAsync();
                        }
                    }, 800);
                }
            };
            cm.registerNetworkCallback(req, netCb);
        } catch (Exception e) {
            netCb = null;   // 老机型不支持就算了，页面轮询仍兜底
        }
    }

    private void unregisterNetworkCallback() {
        if (netCb == null) return;
        try {
            ConnectivityManager cm =
                    (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
            if (cm != null) cm.unregisterNetworkCallback(netCb);
        } catch (Exception ignored) {
        }
        netCb = null;
    }

    // ---- v1.62：USB 共享 / 热点的状态广播 -----------------------------------
    // RNDIS 是手机当网关的下行接口，ConnectivityManager 根本不为它建 Network
    // （实测 dumpsys connectivity 只有 wlan0 一个 NetworkAgent），所以上面那个
    // NET_CAPABILITY_INTERNET 回调永远不会因为「USB 共享刚起来」触发。
    // 系统会发 android.net.conn.TETHER_STATE_CHANGED，这是唯一不需要轮询的事件源。
    // 收不到也不致命：有限退避链 + 解锁探活仍会兜底，只是晚几秒。
    private void registerTetherReceiver() {
        if (tetherRx != null) return;
        try {
            tetherRx = new BroadcastReceiver() {
                @Override
                public void onReceive(Context c, Intent i) {
                    Log.i(TAG_NET, "tether changed: "
                            + (i == null ? "?" : String.valueOf(i.getAction())));
                    connected = false;      // 网段可能整个换了，先当未连接
                    healAttempt = 0;        // 重新给满退避额度
                    if (!discovering) reconnectAsync();
                }
            };
            IntentFilter f = new IntentFilter("android.net.conn.TETHER_STATE_CHANGED");
            if (Build.VERSION.SDK_INT >= 33) {
                registerReceiver(tetherRx, f, Context.RECEIVER_EXPORTED);
            } else {
                registerReceiver(tetherRx, f);
            }
            Log.i(TAG_NET, "tether receiver registered");
        } catch (Throwable t) {
            Log.w(TAG_NET, "tether receiver failed", t);
            tetherRx = null;
        }
    }

    private void unregisterTetherReceiver() {
        if (tetherRx == null) return;
        try {
            unregisterReceiver(tetherRx);
        } catch (Throwable ignored) {
        }
        tetherRx = null;
    }

    // ---- v0.06：AI 事件 TTS 播报 --------------------------------------------
    // 只播「完成 / 异常 / 兜底 / 等确认」类事件；APP 退到后台立刻停、不补播。
    // 播报期间 MicService 仍保持 TCP 连接，只把上行 PCM 换成静音帧，避免自己听自己。

    private void initTts() {
        try {
            tts = new TextToSpeech(MainActivity.this, new TextToSpeech.OnInitListener() {
                @Override
                public void onInit(final int status) {
                    handler.post(new Runnable() {
                        @Override
                        public void run() {
                            if (status == TextToSpeech.SUCCESS) {
                                configureTts();
                                return;
                            }
                            // tts_default_synth=null 时默认引擎可能起不来；这台机器
                            // 已安装 Google TTS，按官方 API 显式指定它兜底一次。
                            Log.w("AgentDashTts", "default init failed status=" + status);
                            initTtsWithEngine("com.google.android.tts");
                        }
                    });
                }
            });
        } catch (Throwable t) {
            Log.w("AgentDashTts", "init failed", t);
        }
    }

    private void initTtsWithEngine(final String engine) {
        try {
            if (tts != null) {
                try {
                    tts.shutdown();
                } catch (Throwable ignored) {
                }
                tts = null;
            }
            tts = new TextToSpeech(MainActivity.this, new TextToSpeech.OnInitListener() {
                @Override
                public void onInit(final int status) {
                    handler.post(new Runnable() {
                        @Override
                        public void run() {
                            if (status == TextToSpeech.SUCCESS) {
                                configureTts();
                            } else {
                                Log.w("AgentDashTts", "engine " + engine
                                        + " init failed status=" + status);
                            }
                        }
                    });
                }
            }, engine);
        } catch (Throwable t) {
            Log.w("AgentDashTts", "engine init failed", t);
        }
    }

    private void configureTts() {
        if (ttsReady || tts == null) return;
        try {
            tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                @Override
                public void onStart(String utteranceId) {
                    final String uid = utteranceId;
                    handler.post(new Runnable() {
                        @Override
                        public void run() {
                            Log.i("AgentDashTts", "onStart " + uid);
                            MicService.setTtsSpeaking(true);
                        }
                    });
                }

                @Override
                public void onDone(String utteranceId) {
                    final String uid = utteranceId;
                    handler.post(new Runnable() {
                        @Override
                        public void run() {
                            finishUtterance(uid, false);
                        }
                    });
                }

                @Override
                @Deprecated
                public void onError(String utteranceId) {
                    final String uid = utteranceId;
                    handler.post(new Runnable() {
                        @Override
                        public void run() {
                            finishUtterance(uid, true);
                        }
                    });
                }

                @Override
                public void onError(String utteranceId, int errorCode) {
                    final String uid = utteranceId;
                    final int code = errorCode;
                    handler.post(new Runnable() {
                        @Override
                        public void run() {
                            Log.w("AgentDashTts", "onError " + uid + " code=" + code);
                            finishUtterance(uid, true);
                        }
                    });
                }

                @Override
                public void onStop(String utteranceId, boolean interrupted) {
                    final String uid = utteranceId;
                    final boolean intr = interrupted;
                    handler.post(new Runnable() {
                        @Override
                        public void run() {
                            Log.i("AgentDashTts", "onStop " + uid
                                    + " interrupted=" + intr);
                            finishUtterance(uid, true);
                        }
                    });
                }
            });

            // 勿扰模式当前 allowMedia=true；USAGE_MEDIA 不会被 DND 掐掉。
            // 不用 USAGE_ASSISTANCE_SONIFICATION：那是 system 类，反而可能被 DND 静音。
            AudioAttributes aa = new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build();
            tts.setAudioAttributes(aa);

            int lang = tts.isLanguageAvailable(Locale.SIMPLIFIED_CHINESE);
            Log.i("AgentDashTts", "zh_CN available=" + langResult(lang));
            if (lang >= TextToSpeech.LANG_AVAILABLE) {
                tts.setLanguage(Locale.SIMPLIFIED_CHINESE);
            } else {
                Log.w("AgentDashTts", "zh_CN voice data missing, keep engine default");
            }
            ttsReady = true;
            pumpQueue();
        } catch (Throwable t) {
            Log.w("AgentDashTts", "configure failed", t);
            ttsReady = false;
        }
    }

    private String langResult(int r) {
        if (r == TextToSpeech.LANG_MISSING_DATA) return "LANG_MISSING_DATA";
        if (r == TextToSpeech.LANG_NOT_SUPPORTED) return "LANG_NOT_SUPPORTED";
        if (r == TextToSpeech.LANG_COUNTRY_VAR_AVAILABLE) return "LANG_COUNTRY_VAR_AVAILABLE";
        if (r == TextToSpeech.LANG_COUNTRY_AVAILABLE) return "LANG_COUNTRY_AVAILABLE";
        if (r == TextToSpeech.LANG_AVAILABLE) return "LANG_AVAILABLE";
        return "code=" + r;
    }

    private void enqueueSpeak(String text) {
        if (!ttsForeground) {
            Log.i("AgentDashTts", "skip: app not foreground");
            return;
        }
        if (text == null) return;
        String s = text.trim();
        if (s.length() == 0) return;
        if (s.length() > 200) s = s.substring(0, 200);
        long now = System.currentTimeMillis();
        // 多个 Agent 同时完成、或适配器重试时，同一句 8 秒内只播一次。
        if (s.equals(lastQueuedText) && now - lastQueuedAt < 8000L) {
            Log.i("AgentDashTts", "skip duplicate: " + s);
            return;
        }
        lastQueuedText = s;
        lastQueuedAt = now;
        if (speechQueue.size() >= 8) speechQueue.poll();   // 队列上限，丢最旧的
        speechQueue.offer(s);
        pumpQueue();
    }

    private void pumpQueue() {
        if (!ttsForeground || !ttsReady || ttsBusy || tts == null) return;
        String s = speechQueue.poll();
        if (s == null || s.length() == 0) return;
        handler.removeCallbacks(releaseMicGate);
        ttsBusy = true;
        activeUtteranceId = "adtts" + (++speechSeq);
        MicService.setTtsSpeaking(true);
        Bundle params = new Bundle();
        params.putString(TextToSpeech.Engine.KEY_PARAM_UTTERANCE_ID, activeUtteranceId);
        params.putFloat(TextToSpeech.Engine.KEY_PARAM_VOLUME, 1.0f);
        int rc = tts.speak(s, TextToSpeech.QUEUE_FLUSH, params, activeUtteranceId);
        Log.i("AgentDashTts", "speak " + activeUtteranceId
                + " rc=" + rc + " text=" + s);
        if (rc != TextToSpeech.SUCCESS) finishUtterance(activeUtteranceId, true);
    }

    private void finishUtterance(String uid, boolean failed) {
        if (!ttsBusy) return;
        if (activeUtteranceId != null && !activeUtteranceId.equals(uid)) return;
        ttsBusy = false;
        activeUtteranceId = null;
        Log.i("AgentDashTts", "finish " + uid + " failed=" + failed);
        if (!ttsForeground) {
            speechQueue.clear();
            MicService.setTtsSpeaking(false);
            return;
        }
        if (!speechQueue.isEmpty()) {
            pumpQueue();
            return;
        }
        // 尾巴延时：等扬声器余音过去再放开麦克风，避免最后半句被自己录回去。
        handler.removeCallbacks(releaseMicGate);
        handler.postDelayed(releaseMicGate, 260);
    }

    private void clearSpeech() {
        handler.removeCallbacks(releaseMicGate);
        speechQueue.clear();
        ttsBusy = false;
        activeUtteranceId = null;
        if (tts != null) {
            try {
                tts.stop();
            } catch (Throwable ignored) {
            }
        }
        MicService.setTtsSpeaking(false);
        Log.i("AgentDashTts", "cleared, mic gate off");
    }

    private boolean micAutoStartEnabled() {
        return getSharedPreferences(PREF, MODE_PRIVATE)
                .getBoolean(KEY_MIC_AUTO, true);
    }

    /** v1.46：屏幕常亮是否开启（默认开，保持老用户原行为）。 */
    private boolean keepScreenOnEnabled() {
        return getSharedPreferences(PREF, MODE_PRIVATE)
                .getBoolean(KEY_KEEP_ON, true);
    }

    /** v1.46：按偏好加/清常亮标志。onStart / onResume / 设置页切换都走这里。
     *  v1.47：加 reason 参数并打日志——用户反复报「过一会儿还是暗」，得能查出是谁清的。 */
    private void applyKeepScreenFlag(String reason) {
        // v1.56：电脑不在线时，即便设置里「屏幕常亮」是开的也不持屏。
        // v1.59：恢复由页面 tick 桥接 / 解锁时一次性探活驱动，无常驻轮询。
        boolean on = keepScreenOnEnabled() && !pcOffline;
        if (on) {
            getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        } else {
            getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        }
        // v1.47：View 级也挂一份。窗口 flag 在「Activity 已暂停但窗口仍可见」的
        // 场景（权限弹窗、系统 sheet 盖在上面）会短暂失效，View 级是第二道保险。
        try {
            if (web != null) web.setKeepScreenOn(on);
        } catch (Throwable ignored) {
        }
        Log.i("AgentDashKeep", "keepScreen=" + on + " reason=" + reason
                + " hasWindowFocus=" + hasWindowFocus());
    }

    private void applyKeepScreenFlag() {
        applyKeepScreenFlag("direct");
    }

    /** v1.47：回到可见状态就把标志补上。
     *  以前在 onPause 里清、onResume 里加，中间那段「暂停了但界面还看得见」
     *  （权限弹窗、系统 sheet、启动瞬间的 stop/start 抖动）是空档，屏幕会照常超时。 */
    @Override
    protected void onStart() {
        super.onStart();
        applyKeepScreenFlag("onStart");
    }

    @Override
    protected void onStop() {
        super.onStop();

        // v1.47：**这里不清标志**。停掉的窗口本来就不在可见窗口列表里，
        // WindowManager 不会把它算成持屏窗口，所以留着标志对省电零影响；
        // 清掉反而会在下一次回来时留出「已 resume、标志还没加上」的空档。
        // 只有用户把设置里的开关关掉时才清（见 applyKeepScreenFlag 的 else 分支）。
        Log.i("AgentDashKeep", "onStop flag-kept on=" + keepScreenOnEnabled());
    }

    /** 启动时自动开麦克风（用当前 base 的主机）；设置页关掉后整段跳过 */
    private void autoStartMic() {
        if (!micAutoStartEnabled()) return;
        if (Build.VERSION.SDK_INT >= 23 && checkSelfPermission(
                android.Manifest.permission.RECORD_AUDIO)
                != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{android.Manifest.permission.RECORD_AUDIO}, REQ_MIC);
            return;
        }
        micHost = hostOf(base);
        startMicService();
    }

    /** "http://192.168.42.x:8865" → "192.168.42.x" */
    private static String hostOf(String url) {
        try {
            String s = url.replace("http://", "").replace("https://", "");
            int i = s.indexOf(':');
            return i > 0 ? s.substring(0, i) : s;
        } catch (Exception e) {
            return null;
        }
    }

    /** 暴露给页面的接口：页面连续几次拿不到数据就调 offline() */
    public class Bridge {
        /** 页面震动反馈（按钮按下 / 音量档位）。WebView 的 Vibration API 被禁时的兜底 */
        @JavascriptInterface
        public void vibrate(final int ms) {
            handler.post(new Runnable() {
                @Override
                public void run() {
                    try {
                        int dur = Math.max(1, Math.min(ms, 60));
                        Vibrator v = (Vibrator) getSystemService(
                                android.content.Context.VIBRATOR_SERVICE);
                        Log.i("AgentDashVib", "call ms=" + dur
                                + " vibrator=" + (v != null)
                                + " has=" + (v != null && v.hasVibrator()));
                        if (v == null || !v.hasVibrator()) return;

                        // 这台机器（Pixel 3 XL / API 31）的 HAL 上报 mSupportedEffects=[]，
                        // 系统预置 CLICK/TICK 只能走 fallback 波形，dumpsys 里实际只有
                        // 18~20ms，手感上等于没震。改成明确时长 + 满幅 oneshot：
                        //   按钮 55ms、音量档位 25ms，都是能实实在在摸到的长度。
                        int realMs = dur <= 15 ? 25 : 55;
                        String effect;
                        if (Build.VERSION.SDK_INT >= 26) {
                            // API 26 起公开、API 33 才废弃；在 API 31 上仍可用。
                            // USAGE_ASSISTANCE_SONIFICATION 会被系统映射成 USAGE_TOUCH，
                            // 触感反馈不受勿扰模式拦截（dumpsys 里已验证）。
                            AudioAttributes aa = new AudioAttributes.Builder()
                                    .setUsage(AudioAttributes.USAGE_ASSISTANCE_SONIFICATION)
                                    .build();
                            v.vibrate(VibrationEffect.createOneShot(realMs, 255), aa);
                            effect = "oneshot " + realMs + "ms amp=255";
                        } else {
                            v.vibrate(realMs);
                            effect = "legacy " + realMs + "ms";
                        }
                        Log.i("AgentDashVib", "vibrate ok ms=" + dur + " effect=" + effect);
                    } catch (Throwable t) {
                        // 桥方法绝不能把 App 弄崩：抓 Throwable（NoSuchMethodError 不是 Exception）
                        Log.w("AgentDashVib", "vibrate failed", t);
                    }
                }
            });
        }

        /** v0.06：页面在前台收到可播报事件时，把「来源：正文」交给原生 TTS。 */
        @JavascriptInterface
        public void speak(final String text) {
            handler.post(new Runnable() {
                @Override
                public void run() {
                    enqueueSpeak(text);
                }
            });
        }

        /** v1.59：页面现有 3 秒 tick 的在线判定结果。迟滞（连续 2 次失败）
         *  在页面侧做，这里只幂等切换，**零新增轮询、零新增网络请求**。 */
        @JavascriptInterface
        public void pcState(final boolean online) {
            handler.post(new Runnable() {
                @Override
                public void run() {
                    applyPcOnline(online, "page");
                }
            });
        }

        @JavascriptInterface
        public void offline() {
            handler.post(new Runnable() {
                @Override
                public void run() {
                    // v1.62：打一条日志 —— 排查「谁在反复重连」时先看这里
                    Log.i(TAG_NET, "offline() from page");
                    reconnectAsync();
                }
            });
        }

        /** 摄像头推流：状态 {"on":true,"cam":0,"msg":"running"} */
        @JavascriptInterface
        public String camState() {
            return CamService.stateJson();
        }

        /** 开摄像头推流，ip 是页面当前的电脑地址（location.hostname） */
        @JavascriptInterface
        public void camStart(final String ip) {
            handler.post(new Runnable() {
                @Override
                public void run() {
                    camHost = ip;
                    if (Build.VERSION.SDK_INT >= 23 && checkSelfPermission(
                            android.Manifest.permission.CAMERA)
                            != android.content.pm.PackageManager.PERMISSION_GRANTED) {
                        requestPermissions(new String[]{android.Manifest.permission.CAMERA},
                                REQ_CAMERA);
                        return;
                    }
                    startCamService();
                }
            });
        }

        @JavascriptInterface
        public void camStop() {
            handler.post(new Runnable() {
                @Override
                public void run() {
                    stopService(new Intent(MainActivity.this, CamService.class));
                }
            });
        }

        @JavascriptInterface
        public void camFlip() {
            handler.post(new Runnable() {
                @Override
                public void run() {
                    Intent i = new Intent(MainActivity.this, CamService.class);
                    i.setAction(CamService.ACTION_FLIP);
                    if (Build.VERSION.SDK_INT >= 26) startForegroundService(i);
                    else startService(i);
                }
            });
        }

        /** 麦克风推流：状态 {"on":true,"host":"192.168.42.x","level":0.12,"msg":"running"} */
        @JavascriptInterface
        public String micState() {
            return MicService.stateJson();
        }

        @JavascriptInterface
        public void micStart(final String ip) {
            handler.post(new Runnable() {
                @Override
                public void run() {
                    micHost = ip;
                    if (Build.VERSION.SDK_INT >= 23 && checkSelfPermission(
                            android.Manifest.permission.RECORD_AUDIO)
                            != android.content.pm.PackageManager.PERMISSION_GRANTED) {
                        requestPermissions(new String[]{android.Manifest.permission.RECORD_AUDIO},
                                REQ_MIC);
                        return;
                    }
                    startMicService();
                }
            });
        }

        @JavascriptInterface
        public void micStop() {
            handler.post(new Runnable() {
                @Override
                public void run() {
                    stopService(new Intent(MainActivity.this, MicService.class));
                }
            });
        }

        /** 设置页「麦克风自动开启」：记住下次启动的行为，关的时候顺手停掉当前服务。
         *  电脑端 /api/config 也存了一份，用来掐断 mic_bridge 的 adb 自动重拉。 */
        @JavascriptInterface
        public void setMicAutoStart(final boolean on) {
            MainActivity.this.getSharedPreferences(PREF, MODE_PRIVATE)
                    .edit().putBoolean(KEY_MIC_AUTO, on).apply();
            if (!on) {
                handler.post(new Runnable() {
                    @Override
                    public void run() {
                        try {
                            stopService(new Intent(MainActivity.this, MicService.class));
                        } catch (Throwable ignored) {
                        }
                    }
                });
            }
        }

        /** v1.46：设置页「屏幕常亮」。存偏好并立刻生效，不用等下次 onResume。
         *  关掉后清 FLAG_KEEP_SCREEN_ON，手机回到系统自动熄屏（本机 30 秒）。 */
        @JavascriptInterface
        public void setKeepScreenOn(final boolean on) {
            MainActivity.this.getSharedPreferences(PREF, MODE_PRIVATE)
                    .edit().putBoolean(KEY_KEEP_ON, on).apply();
            handler.post(new Runnable() {
                @Override
                public void run() {
                    try {
                        applyKeepScreenFlag("settings=" + on);
                    } catch (Throwable ignored) {
                    }
                }
            });
        }
    }

    private static final int REQ_CAMERA = 4711;
    private static final int REQ_MIC = 4712;
    // v1.55（LABOR t_c1147cd711c6）：Android 13+ 的通知运行时权限。
    // 12 及以下不存在这个权限，下面 withNotificationPermission() 直接放行，行为零变化。
    private static final int REQ_NOTIFICATION = 4713;
    /** 等通知权限结果再执行的操作。可能同时点 cam + mic，所以用队列而不是单个 Runnable。 */
    private final ArrayList<Runnable> pendingAfterNotification = new ArrayList<Runnable>();

    /** v1.55：启用推流前先申请 POST_NOTIFICATIONS，回调里再起前台服务。
     *  @return true=已立即执行 action；false=已异步申请，等 onRequestPermissionsResult */
    private boolean withNotificationPermission(final Runnable action) {
        if (Build.VERSION.SDK_INT >= 33 &&
                checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)
                != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            pendingAfterNotification.add(action);
            requestPermissions(new String[]{android.Manifest.permission.POST_NOTIFICATIONS},
                    REQ_NOTIFICATION);
            return false;
        }
        action.run();
        return true;
    }

    private String camHost = null;
    private String micHost = null;

    // v1.55：权限门槛放在 start*Service() 里面，所有入口（按钮、autoStartMic、
    // REQ_CAMERA/REQ_MIC 回调、后台自动拉起）都自动覆盖，不用逐个改调用点。
    private void startCamService() {
        withNotificationPermission(new Runnable() {
            @Override
            public void run() {
                Intent i = new Intent(MainActivity.this, CamService.class);
                i.setAction(CamService.ACTION_START);
                i.putExtra(CamService.EXTRA_HOST, camHost);
                // v1.61：桥握手 —— 把这台电脑缓存的 token 传给服务，连接首包发给 PC 验证
                i.putExtra(CamService.EXTRA_TOKEN, savedToken(camHost));
                if (Build.VERSION.SDK_INT >= 26) startForegroundService(i);
                else startService(i);
            }
        });
    }

    private void startMicService() {
        withNotificationPermission(new Runnable() {
            @Override
            public void run() {
                Intent i = new Intent(MainActivity.this, MicService.class);
                i.setAction(MicService.ACTION_START);
                i.putExtra(MicService.EXTRA_HOST, micHost);
                // v1.61：桥握手 —— 把这台电脑缓存的 token 传给服务，连接首包发给 PC 验证
                i.putExtra(MicService.EXTRA_TOKEN, savedToken(micHost));
                if (Build.VERSION.SDK_INT >= 26) startForegroundService(i);
                else startService(i);
            }
        });
    }

    @Override
    public void onRequestPermissionsResult(int req, String[] perms, int[] res) {
        super.onRequestPermissionsResult(req, perms, res);
        if (req == REQ_CAMERA) {
            if (res.length > 0 && res[0] == android.content.pm.PackageManager.PERMISSION_GRANTED) {
                startCamService();
            } else {
                CamService.msg = "error:没给摄像头权限";
            }
        } else if (req == REQ_MIC) {
            if (res.length > 0 && res[0] == android.content.pm.PackageManager.PERMISSION_GRANTED) {
                startMicService();
            } else {
                MicService.msg = "error:没给录音权限";
            }
        } else if (req == REQ_NOTIFICATION) {
            // v1.55：用户拒绝通知也照常起服务 —— 通知只是提示，不是采集权限，
            // 拒了就把摄像头/麦克风一起废掉属于功能倒退。13+ 上通知不显示是系统行为。
            if (res.length > 0 && res[0] != android.content.pm.PackageManager.PERMISSION_GRANTED) {
                Log.i("AgentDashNotif", "POST_NOTIFICATIONS denied; FGS still starts");
            }
            ArrayList<Runnable> pending = new ArrayList<Runnable>(pendingAfterNotification);
            pendingAfterNotification.clear();
            for (Runnable r : pending) r.run();
        }
    }

    // ---- v1.59：无常驻轮询的在线状态机 -----------------------------------
    /** 一次性探活：只在用户点亮手机时调用一次，**绝不自我调度**。
     *  熄屏后手机端不再有任何新增周期任务。 */
    private void probeOnce() {
        final String host = baseHost();
        final int port = basePort();
        new Thread(new Runnable() {
            @Override
            public void run() {
                final boolean ok = tcpAlive(host, port);
                handler.post(new Runnable() {
                    @Override
                    public void run() {
                        applyPcOnline(ok, "probe-once");
                    }
                });
            }
        }).start();
    }

    /** 在线状态唯一写入口：页面 3 秒 tick 的桥接 / 解锁时一次性探活都走这里。
     *  幂等：状态没变就不碰屏幕标志，避免抖动。 */
    private void applyPcOnline(boolean ok, String reason) {
        if (ok) {
            markConnected("pc-online:" + reason);
            if (pcOffline) {
                pcOffline = false;
                applyKeepScreenFlag("pc-online:" + reason);
                // v1.70：电脑重启/服务重连后，即使页面先经 WiFi 连回来，也马上重新按
                // USB 优先选一次路（USB 可达就切回 USB，不再一直挂在 WiFi 上）。
                preferUsbAsync();
            }
            return;
        }
        // v1.62：页面判定离线也要把「已连接」状态翻掉，否则退避链会以为自己还连着。
        // 这里**不排定时器**：页面自己的 offline() 桥接会触发重连，别变成 3 秒一轮。
        markDisconnected("pc-offline:" + reason);
        if (!pcOffline) {
            pcOffline = true;
            applyKeepScreenFlag("pc-offline:" + reason);
            try {
                if (web != null) web.evaluateJavascript(
                        "if(window.releaseAwake)window.releaseAwake()", null);
            } catch (Throwable ignored) {
            }
        }
    }

    /** 标记「真的连上了」：清退避计数、撤掉在排的重试。 */
    private void markConnected(String why) {
        // 页面 tick 每几秒调一次，只在状态翻转时打日志，别刷屏
        if (!connected) Log.i(TAG_NET, "connected (" + why + ")");
        connected = true;
        healAttempt = 0;
        if (healRunnable != null) handler.removeCallbacks(healRunnable);
        if (verifyRunnable != null) handler.removeCallbacks(verifyRunnable);
    }

    /** 标记「没连上」。只翻状态，不排重试（排重试由失败路径决定，避免抖动）。 */
    private void markDisconnected(String why) {
        if (connected) Log.i(TAG_NET, "disconnected (" + why + ")");
        connected = false;
    }

    /** v1.62：未连接时的有限退避重试。2→4→8→15→30→45→60→60 秒，8 次用完就只等事件
     *  （USB 共享广播 / 网络回调 / 解锁 / 点离线页），不再无限重试 —— 既保证
     *  「开机后网段变了也能自己连回来」，又不在整夜离线时空转耗电。
     *  连上（markConnected）立刻清零，所以**已连接状态下手机端零定时器**。 */
    private void scheduleHeal() {
        if (connected || isFinishing() || healRunnable == null) return;
        if (healAttempt >= HEAL_DELAYS.length) {
            Log.i(TAG_NET, "heal exhausted, waiting for events");
            return;
        }
        int delay = HEAL_DELAYS[healAttempt];
        healAttempt++;
        handler.removeCallbacks(healRunnable);
        handler.postDelayed(healRunnable, delay);
        Log.i(TAG_NET, "heal #" + healAttempt + " in " + delay + "ms base=" + base);
    }

    /** 后台重新发现（已经在发现中就不重复起线程）。
     *  v1.62：这是**唯一**的重连入口，discovering 的清除收在这里的 post 里 ——
     *  以前清除点分散在 discover() 的两个分支，中间抛 Error 就把标志永久卡死。 */
    private void reconnectAsync() {
        if (discovering) return;
        discovering = true;
        Log.i(TAG_NET, "reconnect #" + (healAttempt + 1) + " base=" + base);
        new Thread(new Runnable() {
            @Override
            public void run() {
                String found = null;
                try {
                    found = discover();
                } catch (Throwable t) {
                    // 开机内存紧张时 discover 里可能抛 Error（不是 Exception），
                    // 这里必须接住，否则线程带着 discovering=true 一起死掉。
                    Log.w(TAG_NET, "discover crashed", t);
                }
                final String addr = found;
                handler.post(new Runnable() {
                    @Override
                    public void run() {
                        discovering = false;      // 成功 / 失败 / 异常，都从这儿清
                        if (addr != null && addr.indexOf(':') > 0) {
                            applyFound(addr);
                            // 「找到」不等于「页面能开」，6 秒还没真连上就继续排
                            if (verifyRunnable != null) {
                                handler.removeCallbacks(verifyRunnable);
                                handler.postDelayed(verifyRunnable, 6000);
                            }
                        } else {
                            Log.i(TAG_NET, "discover none, showing offline");
                            showOffline();
                            scheduleHeal();
                        }
                    }
                });
            }
        }).start();
    }

    /** 发现到电脑：换 base、存 last_ip、同步推流地址、重载页面（v1.62 从 discover 提出）。 */
    private void applyFound(String addr) {
        final String ip = addr.substring(0, addr.indexOf(':'));
        Log.i(TAG_NET, "found " + addr);
        base = "http://" + addr;
        getSharedPreferences(PREF, MODE_PRIVATE)
                .edit().putString(KEY_IP, ip).apply();
        // v1.70：走 USB 共享网段时记住电脑地址，下次广播不通时 TCP 兜底优先试它。
        String usbPrefix = usbTetherPrefix();
        if (!usbPrefix.isEmpty() && ip.startsWith(usbPrefix)) {
            getSharedPreferences(PREF, MODE_PRIVATE)
                    .edit().putString(KEY_USB_IP, ip).apply();
        }
        // 这里**不重置 healAttempt**：额度只在真正连上（markConnected）或来事件时重置，
        // 否则「发现到地址但页面打不开」会变成 8 秒一轮的死循环。
        retrying = false;
        offlineShown = false;
        load();
        // v1.02：拿到新 IP 后同步给正在跑（含省电待机）的麦克风。
        // 以前只有开机那次 preferUsbAsync() 会推，网络恢复走 discover()
        // 时 mic 仍拿旧 IP 撞墙；RNDIS 每次开共享都换网段，就一直连不回来。
        // 地址没变则不重启，避免每次广播都把推流掐断重连。
        if (!ip.equals(micHost)) {
            micHost = ip;
            if ((MicService.running || MicService.standby)
                    && micAutoStartEnabled()) startMicService();
        }
        // v1.03：摄像头同步切到刚发现的地址（USB 共享会被电脑排在第一）。
        // 地址相同也无害：CamService 会去重并保留原有 WiFi 兜底。
        if (CamService.running) CamService.preferHost(ip);
        // v1.71：重连先落在 WiFi 时，后台有限重试等 USB 就绪再切过去（USB 共享没开时立即返回）。
        if (usbPrefix.isEmpty() || !ip.startsWith(usbPrefix)) {
            preferUsbAsync();
        }
    }

    /** v0.44：/api/pair 的结果。ok=拿到 token；oldPc=旧电脑端(404)。 */
    private static class PairResult {
        boolean ok = false;
        boolean oldPc = false;
        String token = "";
    }

    /** v1.57：base 里的端口。UDP 发现可能回 18865 等备选端口，
     *  探活用写死的 8865 会永远判离线，所以必须从 base 现读。 */
    private int basePort() {
        String h = base;
        if (h != null) {
            try {
                int colon = h.lastIndexOf(':');
                if (colon > 0) {
                    int p = Integer.parseInt(h.substring(colon + 1).trim());
                    if (p > 0 && p < 65536) return p;
                }
            } catch (Throwable ignored) {
            }
        }
        return PORT;
    }

    /** base 形如 http://ip:8865，取纯主机名给 /api/pair 用。 */
    private String baseHost() {
        String h = base;
        if (h == null) return FALLBACK_IP;
        if (h.startsWith("http://")) h = h.substring(7);
        else if (h.startsWith("https://")) h = h.substring(8);
        int slash = h.indexOf('/');
        if (slash >= 0) h = h.substring(0, slash);
        int colon = h.indexOf(':');
        if (colon > 0) h = h.substring(0, colon);
        return h.length() > 0 ? h : FALLBACK_IP;
    }

    /** 按电脑地址缓存 token：换一台电脑自然用那台自己的凭证。 */
    private String savedToken(String host) {
        return getSharedPreferences(PREF, MODE_PRIVATE)
                .getString(KEY_TOKEN + host, "");
    }

    private void saveToken(String host, String t) {
        getSharedPreferences(PREF, MODE_PRIVATE)
                .edit().putString(KEY_TOKEN + host, t).apply();
    }

    /** 子线程调用：向这台电脑要 token。旧电脑端没有这个路由 → 404。 */
    private PairResult fetchToken(String host) {
        PairResult r = new PairResult();
        java.net.HttpURLConnection c = null;
        try {
            // v1.66：必须带上已缓存 token。v1.61 起 /api/pair 对无凭证请求返回
            // 403 并计入 pair_auth.fail()；手机每轮重载都无凭证请求一次，
            // 10 次（约 30 秒）就把自己 IP 锁 5 分钟，期间连 /api/stats 都 403，
            // 页面 setOnline(false)×2 → offline() → 重载 → 再次失败，死循环黑屏。
            // 带 ?k= 后走「已配对设备」分支 200，success() 顺带清掉失败计数。
            String cached = savedToken(host);
            String url = "http://" + host + ":" + PORT + "/api/pair"
                    + (cached.length() > 0 ? "?k=" + android.net.Uri.encode(cached) : "");
            java.net.URL u = new java.net.URL(url);
            c = (java.net.HttpURLConnection) u.openConnection();
            c.setConnectTimeout(1200);
            c.setReadTimeout(1200);
            c.setRequestMethod("GET");
            int code = c.getResponseCode();
            if (code == 404) { r.oldPc = true; return r; }
            if (code != 200) return r;
            java.io.InputStream in = c.getInputStream();
            java.io.ByteArrayOutputStream bo = new java.io.ByteArrayOutputStream();
            byte[] buf = new byte[512];
            int n;
            while ((n = in.read(buf)) > 0) bo.write(buf, 0, n);
            in.close();
            String s = bo.toString("UTF-8");
            // 响应很小且格式固定 {"token":"..."}，手写取值，不引 JSON 依赖
            int i = s.indexOf("\"token\"");
            if (i < 0) return r;
            int colon = s.indexOf(':', i);
            int q1 = colon < 0 ? -1 : s.indexOf('"', colon + 1);
            int q2 = q1 < 0 ? -1 : s.indexOf('"', q1 + 1);
            if (q2 < 0) return r;
            String t = s.substring(q1 + 1, q2).trim();
            if (t.length() >= 8) { r.token = t; r.ok = true; }
            return r;
        } catch (Exception e) {
            return r;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    private void load() {
        if (web == null) return;
        // v0.26：连不上时 WebView 不保证回调 onReceivedError（连接被挂起/超时），
        // 3.5 秒还没 onPageFinished 就主动显示「正在寻找电脑」，避免一片黑。
        // 每次 load 先撤掉上一轮的计时器，防止多轮重连堆积。
        pageLoaded = false;
        loadFailed = false;      // v1.62：新一轮开始，清掉上一轮的失败标记
        Log.i(TAG_NET, "load " + base);
        if (loadTimeout != null) handler.removeCallbacks(loadTimeout);
        loadTimeout = new Runnable() {
            @Override public void run() {
                if (pageLoaded) return;
                showOffline();
                reconnectAsync();
            }
        };
        handler.postDelayed(loadTimeout, 3500);

        final String host = baseHost();
        final String cached = savedToken(host);
        // 先用手上的 token 立刻渲染，不让用户等一次网络往返
        if (cached.length() > 0) {
            web.loadUrl(base + "/?k=" + cached);
        }
        // v0.44：每次 load 都向当前电脑确认一次 token（局域网一次往返 <10ms），
        // 换电脑 / 电脑重置过 token 都能自愈，不用手动清缓存。
        new Thread(new Runnable() {
            @Override public void run() {
                final PairResult r = fetchToken(host);
                handler.post(new Runnable() {
                    @Override public void run() {
                        if (web == null) return;
                        if (r.ok) {
                            if (!r.token.equals(cached)) {
                                saveToken(host, r.token);
                                web.loadUrl(base + "/?k=" + r.token);
                            }
                        } else if (r.oldPc && cached.length() == 0) {
                            // 只升级了 APK、电脑端还是旧版：用旧版凭证兜底。
                            // 新版电脑端不认这枚值，不构成共享密钥后门。
                            saveToken(host, LEGACY_TOKEN);
                            web.loadUrl(base + "/?k=" + LEGACY_TOKEN);
                        }
                        // 网络失败时什么都不做：交给 3.5s 超时的
                        // showOffline() + reconnectAsync()。若这里随便加载
                        // 一个页面，onPageFinished 会把 pageLoaded 置 true，
                        // 反而再也不重连了。
                    }
                });
            }
        }).start();
    }

    /** 连不上：先给用户一个说明，再偷偷去广播找电脑 */
    private void onLoadFailed() {
        markDisconnected("load-failed");
        showOffline();
        reconnectAsync();
        scheduleHeal();     // 即便这一轮 discover 还在跑，也保证断链后一定还有下一轮
    }

    /** 引导页里的官网链接交给系统浏览器，别在 WebView 里打开（没网时至少能留住网址）。 */
    private boolean openExternal(String u) {
        if (u != null && u.startsWith("https://aivaultpro.com/")) {
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(u)));
            } catch (Exception e) {
            }
            return true;
        }
        return false;
    }

    /** 提示页。第一次连不上就显示，之后每 2 秒静默重试，不反复重绘。
     *  v0.27：分两种 —— 从没连上过说明「还差电脑端」，别再误导用户去查网络。 */
    private void showOffline() {
        // v1.58：这里**不再动 pcOffline**。真机验证发现重连期间 showOffline()
        // 会和原生探活互相抢状态（pc-offline / pc-probe-online 来回抖），
        // 屏幕会跟着闪。屏幕常亮只由 applyPcOnline 一个地方决定。
        if (offlineShown || web == null) return;
        offlineShown = true;
        boolean ever = getSharedPreferences(PREF, MODE_PRIVATE)
                .getBoolean(KEY_EVER, false);
        web.loadDataWithBaseURL(null, ever ? offlineHtml() : guideHtml(),
                "text/html", "utf-8", null);
    }

    /** 连过又断：开机 rndis 未就绪那类真网络问题。
     *  v1.68：按手机系统语言单语显示（之前中英并列）。系统语言 zh → 中文，其它 → 英文。 */
    private String offlineHtml() {
        boolean zh = "zh".equals(Locale.getDefault().getLanguage());
        String title = zh ? "正在寻找电脑" : "Looking for your PC";
        String searching = zh ? "正在局域网内自动搜索" : "Searching the local network";
        String tip = zh ? "WiFi 或 USB 网络共享，任一条通就行" : "WiFi or USB tethering";
        String retryTxt = zh ? "点一下立即重试" : "Tap to retry now";
        return "<!DOCTYPE html><html><head>"
                + "<meta name=viewport content='width=device-width,initial-scale=1'>"
                + "<style>html,body{margin:0;height:100%;background:#000000}"
                + "body{display:flex;flex-direction:column;align-items:center;"
                + "justify-content:center;font-family:sans-serif;color:#8b949e}"
                + "h2{color:#3fb950;font-size:19px;margin:0 0 12px;font-weight:600}"
                + "p{font-size:13px;margin:3px 0}"
                + ".d{display:inline-block;width:7px;height:7px;border-radius:50%;"
                + "background:#d29922;margin-right:7px;vertical-align:middle}"
                + ".a{color:#484f58;margin-top:16px;font-size:11px}"
                + ".r{margin-top:18px;font-size:12px;color:#58a6ff;"
                + "border:1px solid #30363d;border-radius:8px;padding:7px 16px}"
                + "</style></head><body>"
                + "<h2>" + title + "</h2>"
                + "<p><span class=d></span>" + searching + "</p>"
                + "<p class=a>" + tip + "</p>"
                + "<p class=a>" + base + "</p>"
                // v1.62：以前这页是死的（一行 JS 都没有），原生重连链一旦断掉就永远
                // 停在这里，只能重开 App。现在点一下立刻重试（不点也会由退避链重试）。
                + "<div class=r onclick='retry()'>" + retryTxt + "</div>"
                + "<script>function retry(){try{AgentDash.offline()}catch(e){}}</script>"
                + "</body></html>";
    }

    /** v0.27：只装了手机 APK 的用户看到的引导页。
     *  注意：这张页在连不上服务端时显示，拿不到 dashboard/i18n.py 的语言包，
     *  所以中英文案必须在这里成对维护 —— 中文改了英文一定要一起改。
     *  纯 HTML + 内联 data URI 二维码，不联网、不依赖 JS 桥。 */
    private String guideHtml() {
        boolean zh = "zh".equals(Locale.getDefault().getLanguage());
        String url = zh ? URL_ZH : URL_EN;
        String qr = zh ? QR_ZH : QR_EN;
        String title = zh ? "还差一步：安装电脑端" : "One more step: install the PC app";
        String why = zh
                ? "AgentDash 需要电脑端 + 手机端配合。你现在只装了手机端，所以连不上 —— 不是网络问题。"
                : "AgentDash needs both the PC app and the phone app. You only have the phone app, so there is nothing to connect to. This is not a network problem.";
        String how = zh ? "怎么做" : "What to do";
        String s1 = zh ? "在电脑上打开下载页，下载并解压完整安装包"
                       : "On your PC, open the download page and unzip the full package";
        String s2 = zh ? "双击「启动托盘.bat」启动电脑端"
                       : "Run the PC launcher from the unzipped folder";
        String s3 = zh ? "用 USB 连上手机并允许 USB 调试，电脑端会自动装好手机端；回到本页会自动连上"
                       : "Connect the phone over USB and allow USB debugging. The PC app installs the phone app automatically, then this page connects on its own.";
        String qrTip = zh ? "或扫码打开下载页" : "Or scan to open the download page";
        String noNet = zh
                ? "现在没网？记下网址，连上 WiFi 后用电脑打开。装好电脑端后本页会自动跳转。"
                : "Offline right now? Note the URL and open it on your PC later. This page switches over automatically once the PC app is running.";
        return "<!DOCTYPE html><html><head>"
                + "<meta name=viewport content='width=device-width,initial-scale=1'>"
                + "<style>html,body{margin:0;background:#0b0f14;color:#c9d1d9;"
                + "font-family:sans-serif}"
                + ".w{max-width:860px;margin:0 auto;padding:14px 22px}"
                + "h2{color:#3fb950;font-size:17px;margin:0 0 6px;font-weight:600}"
                + "h3{color:#d29922;font-size:13px;margin:10px 0 4px;font-weight:600}"
                + "p{font-size:12px;margin:4px 0;line-height:1.5}"
                + "ol{padding-left:18px;margin:4px 0;font-size:12px;line-height:1.55}"
                + "a{color:#58a6ff;word-break:break-all;font-size:12px}"
                + ".qr{width:104px;height:104px;image-rendering:pixelated;background:#fff;"
                + "padding:5px;border-radius:6px}"
                + ".row{display:flex;gap:18px;align-items:center;flex-wrap:wrap;margin-top:8px}"
                + ".m{color:#6e7681;font-size:11px;margin-top:10px}"
                + "</style></head><body><div class=w>"
                + "<h2>" + title + "</h2><p>" + why + "</p>"
                + "<h3>" + how + "</h3><ol><li>" + s1 + "</li><li>" + s2
                + "</li><li>" + s3 + "</li></ol>"
                + "<div class=row><img class=qr src='data:image/png;base64," + qr + "'>"
                + "<div><p>" + qrTip + "</p><a href='" + url + "'>" + url + "</a>"
                + "<p class=m>aivaultpro.com</p></div></div>"
                + "<p class=m>" + noNet + "</p>"
                + "</div></body></html>";
    }

    /** 启动/重连后后台跑一遍：按 USB 优先的顺序找电脑，找到的比当前更优先就切过去。
     *
     *  为什么要这一步：上次记下的地址可能是 WiFi（比如上次 USB 没开），
     *  而 WiFi 会被路由器跨频段隔离，时通时不通。
     *  v1.70：以前只 TCP 试各网段 .1/.168，找不到 DHCP 分到 .65 这类电脑地址，
     *  等于没生效；现在直接走 discover()（USB 共享网段响应优先），找到更优地址就切换。
     *  v1.71：电脑重启后 USB RNDIS 往往比 WiFi 晚就绪，一次 discover 拿到 WiFi 就
     *  返回会永远停在 WiFi；USB 共享网卡在但拿到的不是 USB 地址时有限重试（3 秒 × 10）。
     */
    private void preferUsbAsync() {
        if (preferring || discovering) return;
        preferring = true;
        new Thread(new Runnable() {
            @Override
            public void run() {
                String best = null;
                try {
                    for (int i = 0; i < USB_PREFER_TRIES; i++) {
                        best = discover();
                        if (best == null || best.indexOf(':') <= 0) break;   // 电脑不可达，交给重连链
                        String pre = usbTetherPrefix();
                        if (!pre.isEmpty() && best.startsWith(pre)) break;   // 已是 USB
                        // v1.71：tether 广播刚到时 rndis0 可能还没拿到 IPv4（prefix 为空），
                        // 只要 USB 共享网卡已启用就继续等它就绪；没开共享才退出。
                        if (pre.isEmpty() && !hasUsbTetherIface()) break;
                        Log.i(TAG_NET, "prefer usb retry " + (i + 1) + " best=" + best);
                        if (i + 1 < USB_PREFER_TRIES) Thread.sleep(USB_PREFER_GAP_MS);
                    }
                } catch (Throwable t) {
                    Log.w(TAG_NET, "prefer usb discover crashed", t);
                } finally {
                    preferring = false;
                }
                if (best == null || best.indexOf(':') <= 0) return;
                final String addr = best;
                final String ip = addr.substring(0, addr.indexOf(':'));
                if (base != null && base.contains(ip + ":")) return;   // 已经是最优地址
                handler.post(new Runnable() {
                    @Override
                    public void run() {
                        applyFound(addr);
                    }
                });
            }
        }).start();
    }

    /** v1.71：是否存在已启用的 USB 网络共享网卡（rndis/usb，可能还没拿到 IPv4）。
     *  tether 广播刚到时 rndis0 往往还没有地址，usbTetherPrefix() 返回空串；
     *  用它区分「USB 共享正在就绪」和「根本没开 USB 共享」。 */
    private boolean hasUsbTetherIface() {
        try {
            Enumeration<NetworkInterface> ifs = NetworkInterface.getNetworkInterfaces();
            while (ifs != null && ifs.hasMoreElements()) {
                NetworkInterface ni = ifs.nextElement();
                if (!ni.isUp() || ni.isLoopback()) continue;
                String name = ni.getName() == null ? "" : ni.getName().toLowerCase();
                String dn = ni.getDisplayName() == null ? "" : ni.getDisplayName().toLowerCase();
                if (name.startsWith("rndis") || name.startsWith("usb")
                        || dn.contains("rndis") || dn.contains("usb")) {
                    return true;
                }
            }
        } catch (Exception e) {
            // 拿不到就按没有 USB 共享处理
        }
        return false;
    }

    /** v1.70：USB 网络共享网卡所在子网的地址前缀（如 "10.157.26."）；没有则返回空串。
     *  用于 discover() 优先采用 USB 共享网段返回的电脑地址，以及记住上次 USB 电脑 IP。 */
    private String usbTetherPrefix() {
        try {
            Enumeration<NetworkInterface> ifs = NetworkInterface.getNetworkInterfaces();
            while (ifs != null && ifs.hasMoreElements()) {
                NetworkInterface ni = ifs.nextElement();
                if (!ni.isUp() || ni.isLoopback()) continue;
                String name = ni.getName() == null ? "" : ni.getName().toLowerCase();
                String dn = ni.getDisplayName() == null ? "" : ni.getDisplayName().toLowerCase();
                boolean usb = name.startsWith("rndis") || name.startsWith("usb")
                        || dn.contains("rndis") || dn.contains("usb");
                if (!usb) continue;
                Enumeration<InetAddress> addrs = ni.getInetAddresses();
                while (addrs.hasMoreElements()) {
                    InetAddress a = addrs.nextElement();
                    if (!(a instanceof Inet4Address)) continue;
                    String ip = a.getHostAddress();
                    int i = ip.lastIndexOf('.');
                    if (i > 0) return ip.substring(0, i + 1);
                }
            }
        } catch (Exception e) {
            // 拿不到就按没有 USB 共享处理
        }
        return "";
    }

    /** 广播一轮 + TCP 候选兜底。**只负责找**，不碰 base / UI / 定时器（v1.62 重构）：
     *  返回 "ip:port"，找不到返回 null，由 reconnectAsync 统一收尾。 */
    private String discover() {
        String first = null;       // 第一个响应（可能是 WiFi）
        String usbBest = null;     // USB 网络共享网段返回的电脑地址（优先）
        String usbPrefix = usbTetherPrefix();
        DatagramSocket sock = null;
        try {
            sock = new DatagramSocket();
            sock.setBroadcast(true);
            sock.setSoTimeout(900);
            byte[] msg = "AGENTDASH?".getBytes("UTF-8");

            List<String> subs = subnetBroadcasts();
            long deadline = System.currentTimeMillis() + 4000;
            byte[] buf = new byte[256];

            while (System.currentTimeMillis() < deadline) {
                // 每轮都重发一次，路由器丢包也能兜住
                sendProbe(sock, msg, "255.255.255.255");
                // 手机所有网卡各自广播一遍：WiFi 断了、只剩 USB 共享时，
                // 靠 USB 共享网段的 .255 这条也能找到电脑
                for (int k = 0; k < subs.size(); k++) sendProbe(sock, msg, subs.get(k));

                long roundEnd = Math.min(deadline, System.currentTimeMillis() + 900);
                while (System.currentTimeMillis() < roundEnd) {
                    DatagramPacket r = new DatagramPacket(buf, buf.length);
                    try {
                        sock.receive(r);
                    } catch (Exception te) {
                        break;   // 这一轮超时，重发
                    }
                    String resp = new String(r.getData(), 0, r.getLength(), "UTF-8").trim();
                    if (resp.startsWith("AGENTDASH!")) {
                        String addr = resp.substring(10).trim();
                        if (first == null) first = addr;
                        // v1.70：USB 共享网段回来的地址优先；收到 WiFi 响应不马上返回，
                        // 同一轮里再等一会儿 USB 那条（电脑重连后不再被 WiFi 抢走）。
                        if (!usbPrefix.isEmpty() && addr.startsWith(usbPrefix)) {
                            usbBest = addr;
                            break;
                        }
                        if (usbPrefix.isEmpty()) break;   // 没有 USB 共享可优先，取首个
                    }
                }
                if (usbBest != null) break;
                if (first != null) break;   // 本轮没有 USB 响应：用第一个（WiFi 兜底），不空等 4 秒
            }
        } catch (Exception e) {
            // 忽略，下面统一当没找到处理
        } finally {
            if (sock != null) sock.close();
        }

        String found = usbBest != null ? usbBest : first;
        // 广播没回应（路由器隔离 / USB 那条路广播不通）→ 直接 TCP 试几个固定地址。
        // 只要插着 USB 线、开了 USB 网络共享，这条路一定能通。
        if (found == null) {
            List<String> cands = candidateIps();
            for (int k = 0; k < cands.size(); k++) {
                String ip = cands.get(k);
                if (tcpAlive(ip)) {
                    found = ip + ":" + PORT;
                    break;
                }
            }
        }

        if (found != null && found.length() > 0 && found.indexOf(':') > 0) return found;
        return null;
    }

    private void sendProbe(DatagramSocket sock, byte[] msg, String host) {
        try {
            sock.send(new DatagramPacket(msg, msg.length,
                    InetAddress.getByName(host), DISCOVER_PORT));
        } catch (Exception e) {
            // 某个广播地址发不出去就算了
        }
    }

    /** 本机所有网卡所在子网的广播地址（WiFi 一条、USB 共享一条……）
     *  比如 192.168.1.x -> 网段广播 .255，USB 共享网段同理 */
    private List<String> subnetBroadcasts() {
        Set<String> out = new LinkedHashSet<String>();
        try {
            Enumeration<NetworkInterface> ifs = NetworkInterface.getNetworkInterfaces();
            while (ifs != null && ifs.hasMoreElements()) {
                NetworkInterface ni = ifs.nextElement();
                if (!ni.isUp() || ni.isLoopback()) continue;
                Enumeration<InetAddress> addrs = ni.getInetAddresses();
                while (addrs.hasMoreElements()) {
                    InetAddress a = addrs.nextElement();
                    if (a instanceof Inet4Address) {
                        String ip = a.getHostAddress();
                        int i = ip.lastIndexOf('.');
                        if (i > 0) out.add(ip.substring(0, i) + ".255");
                    }
                }
            }
        } catch (Exception e) {
            // 拿不到就不发子网广播
        }
        return new ArrayList<String>(out);
    }

    /** 广播搜不到时，按 TCP 顺序试的候选地址：USB 固定地址 + 各网段里常见的电脑地址 */
    private List<String> candidateIps() {
        Set<String> out = new LinkedHashSet<String>();
        for (int k = 0; k < USB_FALLBACK.length; k++) out.add(USB_FALLBACK[k]);
        // v1.70：上次走 USB 共享连上的电脑地址排最前（广播被挡时的兜底）。
        try {
            String lastUsb = getSharedPreferences(PREF, MODE_PRIVATE).getString(KEY_USB_IP, "");
            if (lastUsb != null && lastUsb.length() > 0) out.add(lastUsb);
        } catch (Throwable ignored) {
        }
        try {
            Enumeration<NetworkInterface> ifs = NetworkInterface.getNetworkInterfaces();
            while (ifs != null && ifs.hasMoreElements()) {
                NetworkInterface ni = ifs.nextElement();
                if (!ni.isUp() || ni.isLoopback()) continue;
                Enumeration<InetAddress> addrs = ni.getInetAddresses();
                while (addrs.hasMoreElements()) {
                    InetAddress a = addrs.nextElement();
                    if (!(a instanceof Inet4Address)) continue;
                    String ip = a.getHostAddress();
                    int i = ip.lastIndexOf('.');
                    if (i <= 0) continue;
                    String pre = ip.substring(0, i);
                    out.add(pre + ".168");   // Android USB 共享给电脑的地址
                    out.add(pre + ".1");     // 路由器 / 网关
                }
            }
        } catch (Exception e) {
            // 拿不到就只用固定地址
        }
        return new ArrayList<String>(out);
    }

    /** TCP 连一下 8865，通就算找到（比 UDP 广播可靠，能穿过路由器隔离） */
    private boolean tcpAlive(String ip) {
        return tcpAlive(ip, PORT);
    }

    /** v1.57：探活要跟当前 base 的端口走（电脑可能已让位到 18865）。 */
    private boolean tcpAlive(String ip, int port) {
        Socket s = null;
        try {
            s = new Socket();
            s.connect(new InetSocketAddress(ip, port), 350);
            return true;
        } catch (Exception e) {
            return false;
        } finally {
            try {
                if (s != null) s.close();
            } catch (Exception e) {
                // 关不掉就算了
            }
        }
    }

    /** 系统栏全部隐藏，且从边缘滑动也不会浮出来（immersive sticky） */
    private void hideSystemUi() {
        View decor = getWindow().getDecorView();
        decor.setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) hideSystemUi();
    }

    @Override
    protected void onResume() {
        super.onResume();
        ttsForeground = true;
        hideSystemUi();
        // v1.46：回到前台按偏好恢复常亮；关掉的用户继续跟随系统熄屏
        applyKeepScreenFlag("onResume");
        pumpQueue();
        // v1.02：回到前台就主动重发现一次。开机后 RNDIS 网段漂移、电脑晚开机
        // 等场景，用户点亮手机即触发，不必等页面轮询失败或 20 秒待机兜底。
        // 走后台线程，不阻塞 UI；discovering 标志会挡住重复发现。
        // v1.62：点亮 = 新的一轮，退避额度重置（开机第一次 onResume 时网卡往往还没好）。
        if (!discovering) {
            healAttempt = 0;
            reconnectAsync();
        }
        // v1.59：点亮手机时做**一次性**探活，几毫秒内决定是否恢复常亮。
        // 不循环、不 postDelayed —— 熄屏后手机端零新增开销。
        probeOnce();
        // v1.10：后台检查 APK 更新（6 小时一次；离线/旧电脑端静默跳过），
        // 绝不在 UI 线程请求，也不阻塞看板连接。
        try { Updater.check(this, base); } catch (Throwable ignored) { }
    }

    @Override
    protected void onPause() {
        super.onPause();
        // APP 退到后台 / 锁屏 / 划掉：立刻停播、清队列、放开麦克风，不补播。
        ttsForeground = false;
        clearSpeech();
        // v1.47：这里**不清**常亮标志。onPause 会因为权限弹窗 / 系统 sheet 盖上来触发，
        // 那时界面还看得见，清了就会在弹窗期间熄屏。标志只在用户关设置开关时才清
        // （applyKeepScreenFlag 的 else 分支）。麦克风 PARTIAL_WAKE_LOCK 仍持有，
        // 推流不受影响（这是设计特性，别一起关掉）。
    }

    /** 返回键不退出，改成刷新页面；想退出按 Home 或最近任务划掉 */
    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK) {
            offlineShown = false;
            load();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    protected void onDestroy() {
        ttsForeground = false;
        clearSpeech();
        unregisterNetworkCallback();   // v0.47：注销网络监听，避免泄漏
        unregisterTetherReceiver();    // v1.62：同上，USB 共享状态广播
        if (tts != null) {
            try {
                tts.shutdown();
            } catch (Throwable ignored) {
            }
            tts = null;
        }
        ttsReady = false;
        handler.removeCallbacksAndMessages(null);
        // 真按返回退出时才关摄像头；只是切到后台/息屏的话让它继续推
        if (isFinishing()) {
            try {
                stopService(new Intent(this, CamService.class));
            } catch (Exception ignored) {
            }
        }
        if (web != null) {
            web.loadUrl("about:blank");
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
