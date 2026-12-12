package com.agentdash.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.media.audiofx.AutomaticGainControl;
import android.media.audiofx.NoiseSuppressor;
import android.net.ConnectivityManager;
import android.net.Network;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.Process;
import android.util.Log;

import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Enumeration;
import java.util.List;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * 手机麦克风 → 电脑 的推流服务。
 *
 * AudioRecord 采 48kHz / 16bit / 单声道原始 PCM（VOICE_RECOGNITION，不加 AGC 和降噪，
 * 保真优先，给转录用），走和摄像头同一条思路：一条 TCP 长连接推到电脑 8869。
 *
 * 协议：
 *   连上先发 20 字节握手 "AGENTMIC" + rate(4) + ch(2) + bits(2) + frameMs(4)，全部大端；
 *   之后每帧 4 字节长度 + PCM 字节。
 *
 * 电脑那边（dashboard/mic_bridge.py）收下来写进虚拟声卡（VB-Cable 的 CABLE Input），
 * 转录 App 就能把 CABLE Output 当麦克风选。
 */
public class MicService extends Service {

    public static final String ACTION_START = "mic.start";
    public static final String ACTION_STOP = "mic.stop";
    public static final String EXTRA_HOST = "host";
    /** v1.61：桥握手 token，连接首包发给 PC 验证（鉴权加固） */
    public static final String EXTRA_TOKEN = "auth_token";
    /** 可选：指定采集源，0=自动（默认走下面的优先级） */
    public static final String EXTRA_SRC = "src";

    /** v1.02：待机连不上时自己广播找电脑（不依赖 Activity / adb）。
     *  RNDIS 每次共享都换网段，旧 IP 会失效；发现新地址就并进 hosts。 */
    private static final int DISCOVER_PORT = 8866;
    private static final byte[] DISCOVER_REQ = "AGENTDASH?".getBytes();
    private static final int STANDBY_FAIL_BEFORE_DISCOVER = 2;   // 连续 2 次失败(约40s)就重发现

    public static final int PORT = 8869;

    /** v1.10 机型自适应：采样率从 48k 逐级降级，高的开不了自动往下降。
     *  48k 单声道 16bit = 768kbps，USB 共享毫无压力；低端机型 HAL 可能只给 44.1k/16k。 */
    public static final int[] RATE_CHOICES = {48000, 44100, 16000};
    /** 默认/兼容旧引用；真实握手用下面的 activeRate（实际打开成功的采样率）。 */
    public static final int RATE = 48000;
    public static volatile int activeRate = 48000;
    public static final int FRAME_MS = 20;

    /** 平台 AGC：会把静音也泵到目标电平，默认关闭，改 true 可打开 */
    private static final boolean USE_PLATFORM_AGC = false;

    /** 给页面查状态用 */
    public static volatile boolean running = false;
    public static volatile String msg = "idle";
    public static volatile String activeHost = "";
    /** 最近一帧的峰值电平 0~1，页面可以拿来做跳动条 */
    public static volatile float level = 0f;
    /** 实际用上的采集源（1=MIC 6=VOICE_RECOGNITION 9=UNPROCESSED） */
    public static volatile int audioSource = 0;
    /** v1.10：本次服务实例已选定的采样率（降下来后不随便升回去，避免反复重握手） */
    private volatile int selectedRate = 48000;
    /** v0.49：待机中（服务活着，但没连上电脑，所以不录音、不持唤醒锁） */
    public static volatile boolean standby = false;

    /** v0.06：TTS 播报期间的半双工门控。
     *  true 时采集循环继续读 AudioRecord（排空缓冲），但把上行 PCM 换成静音帧；
     *  TCP 连接 / 前台服务都不停，播完由 MainActivity 的回调置回 false。 */
    public static final AtomicBoolean TTS_SPEAKING = new AtomicBoolean(false);

    public static void setTtsSpeaking(boolean on) {
        TTS_SPEAKING.set(on);
        Log.i("AgentDashMic", "tts gate " + (on ? "on" : "off"));
    }

    private static final String CH_ID = "agentdash_mic";
    private static final int CH_NOTE = 0x0CA2;
    private static final int CONNECT_TIMEOUT_MS = 1200;
    private static final long REPREFER_MS = 60000L;
    /** v1.05：待机兜底自检周期由 20 秒拉长到 3 分钟（用户拍板）。
     *  主力唤醒是电脑端 adb push host（retryNow=true 秒级），这个只是"电脑起来了但没 push"
     *  的最后兜底。一次 connect 约 1.2 秒超时，3 分钟一次耗电可忽略。 */
    private static final long STANDBY_RETRY_MS = 3 * 60 * 1000L;
    /** v1.05：降级迟滞——连续失败这么久才 markLinked(false) 放锁停采。
     *  修的正是实测那 774 次 WakeLock ACQ/REL 抖动：连上→写失败→放锁→再连→再放锁，
     *  在连接边缘反复横跳。升级(→linked)保持果断，降级加确认，抖动即消失。 */
    private static final long UNLINK_GUARD_MS = 8000L;
    /** v1.64：写帧失败后的短重试（只在"自认已连上"期间用）。
     *  原来一律推到 STANDBY_RETRY_MS=3 分钟，而 noteLinkFail 又要求"连续失败 8 秒"
     *  才降级 —— 退避期里连试都不试，8 秒永远攒不满，linked 卡在 true，
     *  看门狗每 20 秒 adb 唤起置的 retryNow 又只在 !linked 分支被检查，全被吞掉。
     *  现象：电脑端桥重启后手机静默好几分钟，必须手动 stop/start。 */
    private static final long WRITE_FAIL_RETRY_MS = 2000L;
    private static final int WRITE_FAIL_GIVEUP = 3;      // 连续 3 次写失败 → 明确降级进待机
    private int writeFails = 0;

    private volatile String[] hosts = new String[0];
    private volatile int hostIdx = 0;
    private volatile long repreferAt = 0;
    /** v0.45：连不上电脑时指数退避（1s→2s→4s→…→30s）。
     *  原来每出一帧就对每个候选主机 connect 一次，断网时会把 CPU / 网络栈烧满。 */
    private volatile long nextRetryAt = 0;
    private volatile int backoffMs = 0;

    private volatile boolean wantRun = false;
    /** 0=自动选择；>0 时强制用这个 AudioSource */
    private volatile int wantSrc = 0;
    /** v0.49：TCP 已经连上电脑 = 有人要音频。只有 linked 时才开 AudioRecord、才持唤醒锁 */
    private volatile boolean linked = false;
    /** 网络变化 / 被电脑端 adb 唤起时置 true，让待机循环立刻重连，不等 3 分钟兜底 */
    private volatile boolean retryNow = false;
    /** v1.02：待机连续失败计数，攒够就触发一次自身 UDP 发现 */
    private int standbyFails = 0;
    /** v1.05：降级迟滞——第一次链路失败的时刻。持续失败够 UNLINK_GUARD_MS 才放锁。 */
    private volatile long firstFailMs = 0;
    /** 前台通知是否已经起过（重复 onStartCommand 时不要反复 startForeground） */
    private boolean fgStarted = false;
    private ConnectivityManager.NetworkCallback netCb;
    private Thread capThread, sendThread;
    private AudioRecord rec;
    private Socket sock;
    private PowerManager.WakeLock wl;   // 屏幕熄灭也持续采麦用的唤醒锁
    private OutputStream out;
    /** v1.61：连接首包发给 PC 的握手 token（AGENTAUTH <token>\n） */
    private volatile String authToken = "";

    /** 免提通路用到的对象：AudioManager + 系统级 AGC / 降噪 */
    private AudioManager am;
    private int prevMode = -1;
    private boolean prevSpeaker = false;
    private AutomaticGainControl agc;
    private NoiseSuppressor ns;

    /** 队列最多压 10 帧（200ms），网络卡住就丢最旧的，不无限吃内存 */
    private final ArrayBlockingQueue<byte[]> queue = new ArrayBlockingQueue<>(25);

    public static String stateJson() {
        return "{\"on\":" + running
                + ",\"standby\":" + standby
                + ",\"host\":\"" + activeHost + "\""
                + ",\"level\":" + String.format("%.3f", level)
                + ",\"src\":" + audioSource
                + ",\"msg\":\"" + msg.replace("\"", "'") + "\"}";
    }

    /** v1.62：从 App 偏好里取这台电脑的 token（键名与 MainActivity 的 KEY_TOKEN 一致）。
     *  服务被 adb / 开机跳板拉起时没有 EXTRA_TOKEN，靠这里补上，否则不发握手。 */
    private String savedToken(String host) {
        if (host == null || host.length() == 0) return "";
        try {
            return getSharedPreferences("agentdash", MODE_PRIVATE)
                    .getString("token_" + host, "");
        } catch (Throwable t) {
            return "";
        }
    }

    private void setHosts(String csv) {
        if (csv == null) return;
        List<String> list = new ArrayList<>();
        for (String s : csv.split(",")) {
            String h = s.trim();
            if (h.length() == 0) continue;
            if (h.startsWith("127.") || h.equals("localhost")) continue;
            if (!list.contains(h)) list.add(h);
        }
        if (list.isEmpty()) return;
        hosts = list.toArray(new String[0]);
        hostIdx = 0;
        repreferAt = 0;
        activeHost = "";
    }

    @Override
    public void onCreate() {
        super.onCreate();
        // v0.49：网络一变（插 USB 共享 / WiFi 重连）就立刻重连电脑，别等 3 分钟兜底周期。
        // 夜间待机时这段回调本身不耗电，是系统在网卡状态变化时叫我们。
        try {
            ConnectivityManager cm = (ConnectivityManager) getSystemService(CONNECTIVITY_SERVICE);
            netCb = new ConnectivityManager.NetworkCallback() {
                @Override
                public void onAvailable(Network n) {
                    retryNow = true;
                }

                @Override
                public void onLost(Network n) {
                    retryNow = true;
                }
            };
            cm.registerDefaultNetworkCallback(netCb);
        } catch (Throwable ignored) {
        }
    }

    @Override
    public IBinder onBind(Intent i) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String act = intent == null ? null : intent.getAction();
        if (ACTION_STOP.equals(act)) {
            stopAll();
            return START_NOT_STICKY;
        }
        if (intent != null && intent.hasExtra(EXTRA_HOST)) {
            String h = intent.getStringExtra(EXTRA_HOST);
            if (h != null && h.trim().length() > 0) setHosts(h);
        }
        if (intent != null && intent.hasExtra(EXTRA_TOKEN)) {
            String t = intent.getStringExtra(EXTRA_TOKEN);
            authToken = (t == null) ? "" : t;
        }
        // v1.62：token 必须能自己找到，不能只依赖「MainActivity 启动时带进来」。
        // 电脑端看门狗是用 adb 拉起的（只给 --es host，没有 token），开机跳板
        // BootService 也不带 —— 那样服务拿到空 token 就不发 AGENTAUTH 握手，
        // 桥按老 APK 处理：窗口外直接拒，窗口内吃掉首帧字节后报 magic 不对，
        // 表现就是「手机在推、电脑收不到」。这里兜底从 App 偏好里读（键名同
        // MainActivity 的 token_<host>），谁拉起都能握手。
        if (authToken == null || authToken.length() == 0) {
            String h = (activeHost != null && activeHost.length() > 0) ? activeHost
                    : (hosts.length > 0 ? hosts[0] : "");
            authToken = savedToken(h);
        }
        if (intent != null && intent.hasExtra(EXTRA_SRC)) {
            int s = intent.getIntExtra(EXTRA_SRC, 0);
            if (s > 0 && s != wantSrc) {
                wantSrc = s;
                closeRec();      // 打断当前采集，循环会用新采集源重开
            }
        }
        retryNow = true;            // 被电脑端 adb 唤起时，立刻试连，不等待机重试周期
        startForegroundNote();
        if (linked) acquireWakeLock();   // v0.49：只有真在推流才持唤醒锁
        if (!running) startMic();
        return START_STICKY;
    }

    private void startForegroundNote() {
        if (fgStarted) {
            updateNote();
            return;
        }
        fgStarted = true;
        startForeground(CH_NOTE, buildNote());
    }

    /** v0.49：通知文案分两态 —— 真在推流 / 待机等电脑。省电靠的就是这个待机态。 */
    private Notification buildNote() {
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel ch = new NotificationChannel(
                    CH_ID, "麦克风推流", NotificationManager.IMPORTANCE_LOW);
            ch.setShowBadge(false);
            nm.createNotificationChannel(ch);
        }
        Notification.Builder b = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, CH_ID)
                : new Notification.Builder(this);
        // v0.49：把「关界面」和「关麦克风」分开。锁屏/退桌面时推流继续，
        // 真要停就点通知栏这个按钮，不用再回到看板里找。
        Intent stop = new Intent(this, MicService.class).setAction(ACTION_STOP);
        PendingIntent pi = PendingIntent.getService(this, 1, stop,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        b.setContentTitle(linked ? "手机麦克风正在推给电脑" : "手机麦克风待机中")
                .setContentText(linked
                        ? "锁屏/退桌面不影响 · 点「停止」才关"
                        : "电脑不在线 · 不录音不耗电，连上自动开")
                .setSmallIcon(android.R.drawable.ic_btn_speak_now)
                .setOngoing(true)
                .addAction(android.R.drawable.ic_menu_close_clear_cancel, "停止麦克风", pi);
        return b.build();
    }

    private void updateNote() {
        try {
            NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
            nm.notify(CH_NOTE, buildNote());
        } catch (Throwable ignored) {
        }
    }

    /** 连上 / 断开电脑时统一切换：唤醒锁 + 通知文案 + 待机标志 */
    private void markLinked(boolean on) {
        if (linked == on) return;
        linked = on;
        if (on) {
            firstFailMs = 0;             // v1.05：连上了，清掉降级迟滞计时
            acquireWakeLock();
        } else {
            releaseWakeLock();
        }
        updateNote();
        Log.i("AgentDashMic", on ? "linked -> streaming" : "unlinked -> standby");
    }

    /** v1.05 降级迟滞：链路失败先记时刻，不立刻放锁；连续失败够 8 秒才 markLinked(false)。
     *  连接边缘的偶发单帧失败不再触发 ACQ/REL 抖动（实测一晚 774 次的元凶）。 */
    private void noteLinkFail() {
        if (firstFailMs == 0) {
            firstFailMs = System.currentTimeMillis();
        } else if (System.currentTimeMillis() - firstFailMs >= UNLINK_GUARD_MS) {
            markLinked(false);
            firstFailMs = 0;
        }
    }

    private void acquireWakeLock() {
        if (wl != null && wl.isHeld()) return;
        try {
            PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
            wl = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "AgentMic::stream");
            wl.acquire();   // 一直持有，直到服务停止（onDestroy 释放）
        } catch (Exception ignored) {
        }
    }

    private void releaseWakeLock() {
        if (wl != null && wl.isHeld()) {
            try { wl.release(); } catch (Exception ignored) {
            }
        }
        wl = null;
    }

    // ---------------------------------------------------------------- 采集

    private void startMic() {
        if (Build.VERSION.SDK_INT >= 23
                && checkSelfPermission(android.Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED) {
            fail("没有录音权限");
            return;
        }
        wantRun = true;
        // v0.49：免提通路（MODE_IN_COMMUNICATION + 扬声器）挪到真正开始录音那一刻，
        // 待机期间不碰系统音频模式，免得影响手机上别的音频。
        if (sendThread == null) {
            sendThread = new Thread(senderLoop, "mic-send");
            sendThread.setDaemon(true);
            sendThread.start();
        }
        if (capThread == null) {
            capThread = new Thread(captureLoop, "mic-cap");
            capThread.setDaemon(true);
            capThread.start();
        }
    }

    /**
     * 切到"免提通话"通路。
     *
     * 普通录音（VOICE_RECOGNITION / MIC）是按近讲调的：嘴巴离手机十几厘米才有正常电平，
     * 隔一米基本只剩底噪。MODE_IN_COMMUNICATION + 扬声器 是手机厂商专门为免提会议调的
     * 那一套，采集增益高、带双麦降噪，代价是采样率可能被压到 16k、会有轻微处理痕迹。
     * 对语音转录来说这个取舍是划算的。
     */
    private void enterFarFieldMode() {
        try {
            if (am == null) am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            if (prevMode < 0) {                     // 只在第一次进来时记原值
                prevMode = am.getMode();
                prevSpeaker = am.isSpeakerphoneOn();
            }
            am.setMode(AudioManager.MODE_IN_COMMUNICATION);
            am.setSpeakerphoneOn(true);
        } catch (Throwable ignored) {
            // 有些机型不让改，退化成普通录音，不影响推流
        }
    }

    private void exitFarFieldMode() {
        try {
            if (am != null && prevMode >= 0) {
                am.setSpeakerphoneOn(prevSpeaker);
                am.setMode(prevMode);
            }
        } catch (Throwable ignored) {
        }
        prevMode = -1;
    }

    /** 打开系统级 AGC / 降噪（挂在这次 AudioRecord 的 session 上） */
    private void enableEffects() {
        releaseEffects();
        if (rec == null) return;
        int sid = rec.getAudioSessionId();
        try {
            // 平台 AGC 会把静音也"泵"到目标电平（底噪被拉到 -30dBFS 左右），
            // 对转录反而不好，所以默认不开；要开改这里。
            if (USE_PLATFORM_AGC && AutomaticGainControl.isAvailable()) {
                agc = AutomaticGainControl.create(sid);
                if (agc != null) agc.setEnabled(true);
            }
        } catch (Throwable ignored) {
        }
        try {
            if (NoiseSuppressor.isAvailable()) {
                ns = NoiseSuppressor.create(sid);
                if (ns != null) ns.setEnabled(true);
            }
        } catch (Throwable ignored) {
        }
    }

    private void releaseEffects() {
        try {
            if (agc != null) { agc.setEnabled(false); agc.release(); }
        } catch (Throwable ignored) {
        }
        try {
            if (ns != null) { ns.setEnabled(false); ns.release(); }
        } catch (Throwable ignored) {
        }
        agc = null;
        ns = null;
    }

    private final Runnable captureLoop = new Runnable() {
        @Override
        public void run() {
            // 采集线程必须是音频级优先级。默认优先级下，只要系统有别的活（这台机器
            // 3.5G/3.6G 内存吃满、swap 1.3G），读 960 帧就会晚回来 200~700ms，
            // HAL 的 20ms 缓冲随即 overrun —— 电脑端看到的就是"空档 0.2~0.7s"。
            // 实测这就是抖动缓冲必须开很大、以及偶尔断一下的直接原因。
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO);
            // v1.10：采样率/帧长按实际选中的档位算，不再写死 48k。
            int frameSamples = selectedRate * FRAME_MS / 1000;
            short[] buf = new short[frameSamples];

            while (wantRun) {
                // v0.49 省电待机：没连上电脑就不开 AudioRecord（实测音频占整机耗电 97%），
                // 也不持唤醒锁。服务本身留着，否则 Android 14 之后不好再拉起来。
                if (!linked) {
                    closeRec();
                    exitFarFieldMode();
                    running = false;
                    standby = true;
                    level = 0f;
                    msg = "standby";
                    sleepQuiet(300);
                    continue;
                }
                standby = false;
                enterFarFieldMode();
                try {
                    // v1.10：当前档位打不开就降一档；降级时断链重连，让握手带上新采样率。
                    int minBuf = AudioRecord.getMinBufferSize(
                            selectedRate, AudioFormat.CHANNEL_IN_MONO,
                            AudioFormat.ENCODING_PCM_16BIT);
                    int frameNow = selectedRate * FRAME_MS / 1000;
                    int bufBytes = Math.max(minBuf * 2, frameNow * 2 * 4);
                    rec = minBuf > 0 ? openRec(selectedRate, bufBytes) : null;
                    if (rec == null) {
                        int lower = lowerRate(selectedRate);
                        if (lower > 0) {
                            android.util.Log.w("AgentMic", "rate " + selectedRate
                                    + " 打不开，降到 " + lower);
                            selectedRate = lower;
                            activeRate = lower;
                            closeSocket();
                            sleepQuiet(120);
                            continue;
                        }
                        fail("麦克风打不开");
                        sleepQuiet(1000);
                        continue;
                    }
                    if (frameNow != frameSamples || buf.length != frameNow) {
                        frameSamples = frameNow;
                        buf = new short[frameSamples];
                    }
                    activeRate = selectedRate;
                    rec.startRecording();
                    enableEffects();
                    running = true;
                    msg = "running";
                    long lastLog = 0;

                    while (wantRun && linked) {
                        int n = rec.read(buf, 0, frameSamples);
                        if (n <= 0) {
                            if (n == AudioRecord.ERROR_INVALID_OPERATION
                                    || n == AudioRecord.ERROR_DEAD_OBJECT) break;
                            sleepQuiet(5);
                            continue;
                        }
                        // v0.06：播报期间继续读麦克风（排空 HAL 缓冲），但上行换成静音帧。
                        // 不 stopService、不断 TCP，避免 mic_bridge 的守护把服务重新拉起来，
                        // 也避免播报结束后把积压的扬声器余音一次性送回电脑。
                        if (TTS_SPEAKING.get()) {
                            Arrays.fill(buf, 0, n, (short) 0);
                            level = 0f;
                        } else {
                            // 峰值电平：给页面做跳动条
                            int peak = 0;
                            for (int i = 0; i < n; i++) {
                                int v = Math.abs(buf[i]);
                                if (v > peak) peak = v;
                            }
                            level = Math.min(1f, peak / 32768f);
                        }

                        byte[] pcm = new byte[n * 2];
                        for (int i = 0; i < n; i++) {
                            short s = buf[i];
                            pcm[i * 2] = (byte) (s & 0xFF);
                            pcm[i * 2 + 1] = (byte) ((s >> 8) & 0xFF);
                        }
                        if (!queue.offer(pcm)) {          // 满了丢最旧的
                            queue.poll();
                            queue.offer(pcm);
                        }
                        long now = System.currentTimeMillis();
                        if (now - lastLog > 5000) {
                            lastLog = now;
                            msg = "running";
                        }
                    }
                    closeRec();
                    if (wantRun && linked) {              // 意外中断，重开一次
                        msg = "restart";
                        sleepQuiet(300);
                    }
                } catch (Throwable t) {
                    fail("采集异常: " + t.getClass().getSimpleName());
                    closeRec();
                    sleepQuiet(800);
                }
            }
            running = false;
            standby = false;
            level = 0f;
        }
    };

    /**
     * 选采集源。实测（Pixel 3 XL / Android 12，手机平放桌面、人距约 50cm）：
     *   VOICE_RECOGNITION(6)  中位 raw ≈ 0.0035   ← 最响，首选
     *   MIC(1)                中位 raw ≈ 0.0014
     *   UNPROCESSED(9)        中位 raw ≈ 0.0003（跟底噪一样，等于收不到）
     *   VOICE_COMMUNICATION(7) 被系统处理掉，中位 ≈ 0.00005
     * 所以默认链改成 VOICE_RECOGNITION → MIC → UNPROCESSED。
     * 注意：不同机型结论可能不同，换机后应重新测一遍。
     */
    /** v1.10：采样率降级链的下一档；到底了返回 0。 */
    private static int lowerRate(int rate) {
        // RATE_CHOICES 从高到低排，直接返回第一个比当前低的档位。
        for (int r : RATE_CHOICES) {
            if (r < rate) return r;
        }
        return 0;
    }

    /** v1.10：短探 3 帧的峰值，用来判断"能开且非静音"。返回时 AudioRecord 已 stop。 */
    private static int probePeak(AudioRecord r, int frames) {
        short[] b = new short[Math.max(160, frames)];
        int peak = 0;
        try {
            r.startRecording();
            for (int i = 0; i < 3; i++) {
                int n = r.read(b, 0, b.length);
                if (n <= 0) continue;
                for (int j = 0; j < n; j++) {
                    int v = Math.abs(b[j]);
                    if (v > peak) peak = v;
                }
            }
        } catch (Throwable ignored) {
        } finally {
            try { r.stop(); } catch (Throwable ignored) { }
        }
        return peak;
    }

    /** v1.10：源优先级 VOICE_RECOGNITION → MIC → UNPROCESSED；取能开且非静音的。
     *  三个源都近乎静音（安静房间）时退回第一个能开的，保证不断流。 */
    private AudioRecord openRec(int rate, int bufBytes) {
        int[] srcs;
        if (wantSrc > 0) {
            srcs = new int[]{wantSrc,
                    MediaRecorder.AudioSource.VOICE_RECOGNITION,
                    MediaRecorder.AudioSource.MIC};
        } else {
            srcs = new int[]{
                    MediaRecorder.AudioSource.VOICE_RECOGNITION,
                    MediaRecorder.AudioSource.MIC,
                    MediaRecorder.AudioSource.UNPROCESSED};
        }
        AudioRecord fallback = null;
        int fallbackSrc = 0;
        for (int src : srcs) {
            AudioRecord r = null;
            try {
                r = new AudioRecord(src, rate, AudioFormat.CHANNEL_IN_MONO,
                        AudioFormat.ENCODING_PCM_16BIT, bufBytes);
                if (r.getState() != AudioRecord.STATE_INITIALIZED) {
                    android.util.Log.i("AgentMic", "rate=" + rate
                            + " source=" + src + " ok=false");
                    r.release();
                    continue;
                }
                preferBuiltinMic(r);
                int peak = probePeak(r, rate * FRAME_MS / 1000);
                String dev = "?";
                try {
                    android.media.AudioDeviceInfo rd = r.getRoutedDevice();
                    if (rd != null) dev = String.valueOf(rd.getType());
                } catch (Throwable ignored) {
                }
                android.util.Log.i("AgentMic", "rate=" + rate + " source=" + src
                        + " ok=true peak=" + peak + " 路由设备=" + dev);
                if (peak >= 40) {              // ≈ -58dBFS：能开且有实际电平
                    audioSource = src;
                    activeRate = rate;
                    return r;
                }
                if (fallback == null) {
                    fallback = r;
                    fallbackSrc = src;
                } else {
                    r.release();
                }
            } catch (Throwable t) {
                android.util.Log.i("AgentMic", "rate=" + rate + " source=" + src
                        + " 异常 " + t);
                try { if (r != null) r.release(); } catch (Throwable ignored) { }
            }
        }
        if (fallback != null) {
            android.util.Log.w("AgentMic", "rate=" + rate
                    + " 三源都静音，退回首个可用源=" + fallbackSrc);
            audioSource = fallbackSrc;
            activeRate = rate;
            return fallback;
        }
        return null;
    }

    /**
     * 强制走内置麦克风（机身底部那颗）。
     *
     * 不加这一步时，系统会把 VOICE_COMMUNICATION / MIC 这类源路由到
     * AUDIO_DEVICE_IN_BACK_MIC（背面那颗降噪参考麦）。手机平放在桌上，
     * 背面朝下被桌面挡住，采到的就是 -70dBFS 左右的死电平 —— 这就是
     * "必须把嘴凑到手机边上才行"的根因。
     */
    private void preferBuiltinMic(AudioRecord r) {
        try {
            if (am == null) am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            android.media.AudioDeviceInfo best = null;
            for (android.media.AudioDeviceInfo d
                    : am.getDevices(AudioManager.GET_DEVICES_INPUTS)) {
                if (d.getType() == android.media.AudioDeviceInfo.TYPE_BUILTIN_MIC) {
                    best = d;
                    break;
                }
            }
            if (best != null) {
                boolean ok = r.setPreferredDevice(best);
                android.util.Log.i("AgentMic", "prefer builtin mic id=" + best.getId()
                        + " ok=" + ok);
            } else {
                android.util.Log.i("AgentMic", "没找到内置麦克风设备");
            }
        } catch (Throwable t) {
            android.util.Log.i("AgentMic", "preferBuiltinMic 异常 " + t);
        }
    }

    private void closeRec() {
        releaseEffects();
        try {
            if (rec != null) {
                if (rec.getRecordingState() == AudioRecord.RECORDSTATE_RECORDING) rec.stop();
            }
        } catch (Exception ignored) {
        }
        try {
            if (rec != null) rec.release();
        } catch (Exception ignored) {
        }
        rec = null;
    }

    // ---------------------------------------------------------------- 发送

    private final Runnable senderLoop = new Runnable() {
        @Override
        public void run() {
            // 发送线程也要抬优先级：它一被抢占，队列就积压，积满 25 帧就开始丢最旧的。
            // 比采集低一档（AUDIO 而不是 URGENT_AUDIO），够用且不和采集抢。
            Process.setThreadPriority(Process.THREAD_PRIORITY_AUDIO);
            boolean handshake = false;
            while (wantRun) {
                // v0.49 待机 / v1.05：不攒帧、不持锁，最多每 3 分钟试连一次电脑。
                // 网络变化或被电脑端 adb 唤起时 retryNow=true，立刻试，不等周期。
                if (!linked) {
                    queue.clear();
                    closeSocket();
                    handshake = false;
                    if (hosts.length == 0) {
                        msg = "standby";
                        sleepQuiet(1000);
                        continue;
                    }
                    long nowIdle = System.currentTimeMillis();
                    if (!retryNow && nowIdle < nextRetryAt) {
                        sleepQuiet(1000);
                        continue;
                    }
                    retryNow = false;
                    if (ensureSocket()) {
                        markLinked(true);
                        backoffMs = 0;
                        nextRetryAt = 0;
                        standbyFails = 0;
                    } else {
                        nextRetryAt = System.currentTimeMillis() + STANDBY_RETRY_MS;
                        // v1.02：连续几次连不上 → 电脑 IP 可能变了（RNDIS 网段漂移 /
                        // 电脑换 WiFi）。自己 UDP 广播找一次，找到就把新 IP 并进 hosts，
                        // 下一轮就能连上。不依赖 Activity 在前台，锁屏后台也能自愈。
                        if (++standbyFails >= STANDBY_FAIL_BEFORE_DISCOVER) {
                            standbyFails = 0;
                            discoverAndAddHost();
                        }
                    }
                    continue;
                }
                byte[] pcm;
                try {
                    pcm = queue.poll(1, TimeUnit.SECONDS);
                } catch (InterruptedException e) {
                    return;
                }
                if (pcm == null) continue;
                if (hosts.length == 0) continue;

                long nowMs = System.currentTimeMillis();
                // v1.64：看门狗/adb 唤起时置的 retryNow，以前只在 !linked 分支被读，
                // 一旦卡在 "linked=true 但链路已死" 就永远读不到。这里补上：
                // 只在确实处于退避/失败态时强制拆掉旧 socket 立刻重连，健康推流不受影响。
                if (retryNow && nowMs < nextRetryAt) {
                    retryNow = false;
                    closeSocket();
                    handshake = false;
                    nextRetryAt = 0;
                    firstFailMs = 0;
                    writeFails = 0;
                }
                // v0.45：退避期内只丢帧，不再发起 connect（原来每帧重连会烧满 CPU）
                if (nowMs < nextRetryAt) continue;
                if (hostIdx != 0 && nowMs >= repreferAt) {
                    closeSocket();
                    hostIdx = 0;
                    handshake = false;
                    msg = "retry preferred";
                }

                if (!ensureSocket()) {
                    // v0.49：连不上就进待机（放唤醒锁 + 停采集），不再空转烧 CPU。
                    // v1.05：加降级迟滞——偶发单帧失败不立刻放锁，连续失败 8 秒才降级，消抖。
                    noteLinkFail();
                    nextRetryAt = System.currentTimeMillis() + STANDBY_RETRY_MS;
                    handshake = false;
                    continue;
                }
                try {
                    if (!handshake) {
                        out.write(handshakeBytes());
                        handshake = true;
                    }
                    out.write(new byte[]{
                            (byte) (pcm.length >>> 24), (byte) (pcm.length >>> 16),
                            (byte) (pcm.length >>> 8), (byte) pcm.length});
                    out.write(pcm);
                    out.flush();
                    firstFailMs = 0;            // v1.05：写成功，清掉降级迟滞计时
                    backoffMs = 0;              // v0.45：链路恢复，退避清零
                    writeFails = 0;             // v1.64：链路恢复，写失败计数清零
                    nextRetryAt = 0;
                } catch (Exception e) {
                    closeSocket();
                    handshake = false;
                    // v1.64：写失败不能一律推 3 分钟。先短重试几次；连续 WRITE_FAIL_GIVEUP
                    // 次都失败就明确 markLinked(false) 进待机，交给 standby 分支接管。
                    // 这样既保留 v1.05 的"偶发单帧失败不抖动"，又不会卡死在 linked=true。
                    writeFails++;
                    if (writeFails >= WRITE_FAIL_GIVEUP) {
                        writeFails = 0;
                        firstFailMs = 0;
                        markLinked(false);
                        nextRetryAt = System.currentTimeMillis() + STANDBY_RETRY_MS;
                    } else {
                        noteLinkFail();         // v1.05：迟滞降级，避免边缘抖动反复放锁
                        nextRetryAt = System.currentTimeMillis() + WRITE_FAIL_RETRY_MS;
                    }
                    // v1.16：先快照，避免 hosts 被主线程换掉后 %0 或越界
                    String[] hs = hosts;
                    if (hs.length > 0) hostIdx = (hostIdx + 1) % hs.length;
                    repreferAt = System.currentTimeMillis() + REPREFER_MS;
                    msg = "failover -> " + (hs.length > 0 ? hs[hostIdx] : "");
                }
            }
        }
    };

    /** "AGENTMIC" + rate(4) + ch(2) + bits(2) + frameMs(4)，大端 */
    private static byte[] handshakeBytes() {
        byte[] b = new byte[20];
        byte[] magic = "AGENTMIC".getBytes();
        System.arraycopy(magic, 0, b, 0, 8);
        putInt(b, 8, activeRate);   // v1.10：握手告诉电脑实际采样率（可能因机型降级）
        b[12] = 0;
        b[13] = 1;                       // channels
        b[14] = 0;
        b[15] = 16;                      // bits
        putInt(b, 16, FRAME_MS);
        return b;
    }

    private static void putInt(byte[] b, int off, int v) {
        b[off] = (byte) (v >>> 24);
        b[off + 1] = (byte) (v >>> 16);
        b[off + 2] = (byte) (v >>> 8);
        b[off + 3] = (byte) v;
    }

    /** v1.02：待机自愈——UDP 广播问电脑在哪，拿到新地址就并进 hosts 最前面。
     *  电脑端 server.py 的 discover_loop() 收到 "AGENTDASH?" 会回 "AGENTDASH!ip:8865"。
     *  全程只读一次网络，不持锁、不碰常亮；广播 2 秒超时就放弃，开销可忽略。 */
    private void discoverAndAddHost() {
        DatagramSocket sock = null;
        try {
            sock = new DatagramSocket();
            sock.setBroadcast(true);
            sock.setSoTimeout(600);
            byte[] buf = new byte[256];
            long deadline = System.currentTimeMillis() + 2000;
            String found = null;
            while (System.currentTimeMillis() < deadline && found == null) {
                sendProbe(sock, DISCOVER_REQ, "255.255.255.255");
                // 每个网卡所在子网也广播一遍：WiFi 断了只剩 USB、或反之，都能覆盖
                Enumeration<NetworkInterface> ifs = NetworkInterface.getNetworkInterfaces();
                while (ifs != null && ifs.hasMoreElements()) {
                    NetworkInterface ni = ifs.nextElement();
                    if (!ni.isUp() || ni.isLoopback()) continue;
                    Enumeration<InetAddress> as = ni.getInetAddresses();
                    while (as.hasMoreElements()) {
                        InetAddress a = as.nextElement();
                        if (a instanceof Inet4Address) {
                            String ip = a.getHostAddress();
                            int d = ip.lastIndexOf('.');
                            if (d > 0) sendProbe(sock, DISCOVER_REQ, ip.substring(0, d) + ".255");
                        }
                    }
                }
                long roundEnd = Math.min(deadline, System.currentTimeMillis() + 600);
                while (System.currentTimeMillis() < roundEnd) {
                    DatagramPacket r = new DatagramPacket(buf, buf.length);
                    try {
                        sock.receive(r);
                    } catch (Exception te) {
                        break;
                    }
                    String resp = new String(r.getData(), 0, r.getLength()).trim();
                    if (resp.startsWith("AGENTDASH!")) {
                        found = resp.substring(10).trim();
                        break;
                    }
                }
            }
            if (found != null) {
                int colon = found.indexOf(':');
                String ip = colon > 0 ? found.substring(0, colon) : found;
                if (ip.length() > 0 && !ip.equals("127.0.0.1")) addHost(ip);
            }
        } catch (Throwable ignored) {
        } finally {
            if (sock != null) sock.close();
        }
    }

    private void sendProbe(DatagramSocket sock, byte[] msg, String host) {
        try {
            sock.send(new DatagramPacket(msg, msg.length, InetAddress.getByName(host), DISCOVER_PORT));
        } catch (Throwable ignored) {
        }
    }

    /** 把新发现的地址插到 hosts 最前，下次重试优先用它；已有的不重复加 */
    private synchronized void addHost(String ip) {
        // v1.16：hosts 是 volatile 引用，多次读可能拿到不同数组 → arraycopy 越界
        String[] cur = hosts;
        for (String h : cur) if (h.equals(ip)) return;
        String[] nh = new String[cur.length + 1];
        nh[0] = ip;
        System.arraycopy(cur, 0, nh, 1, cur.length);
        hosts = nh;
        hostIdx = 0;
    }

    private boolean ensureSocket() {
        if (sock != null && !sock.isClosed() && sock.isConnected()) return true;
        closeSocket();
        // v1.16：hosts 会被主线程 setHosts() 整组替换，必须先快照再遍历。
        // 原来读 hosts.length 后再读 hosts[i]，两次读的是不同数组 → ArrayIndexOutOfBounds
        // 直接崩掉整个进程（2026-11-29 14:07 mic-send 线程崩过）。
        String[] hs = hosts;
        if (hs == null || hs.length == 0) return false;
        int n = hs.length;
        int start = (hostIdx >= 0 && hostIdx < n) ? hostIdx : 0;
        for (int k = 0; k < n; k++) {
            int i = (start + k) % n;
            String h = hs[i];
            if (h == null || h.length() == 0) continue;
            try {
                Socket s = new Socket();
                s.connect(new InetSocketAddress(h, PORT), CONNECT_TIMEOUT_MS);
                s.setTcpNoDelay(true);
                sock = s;
                out = s.getOutputStream();
                // v1.61：连接首包发 token 握手，PC 验不过会立即断开。
                String tok = authToken;
                if (tok != null && tok.length() > 0) {
                    out.write(("AGENTAUTH " + tok + "\n").getBytes("UTF-8"));
                    out.flush();
                }
                hostIdx = i;
                activeHost = h;
                msg = "linked " + h;
                if (i != 0) repreferAt = System.currentTimeMillis() + REPREFER_MS;
                return true;
            } catch (Exception ignored) {
            }
        }
        activeHost = "";
        msg = "连不上电脑 " + hs[start];
        return false;
    }

    private void closeSocket() {
        try {
            if (out != null) out.close();
        } catch (Exception ignored) {
        }
        try {
            if (sock != null) sock.close();
        } catch (Exception ignored) {
        }
        out = null;
        sock = null;
    }

    private void sleepQuiet(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException ignored) {
        }
    }

    private void fail(String why) {
        msg = "error:" + why;
        running = false;
    }

    private void stopAll() {
        wantRun = false;
        running = false;
        standby = false;
        linked = false;
        writeFails = 0;             // v1.64：停服务时清掉写失败计数
        level = 0f;
        TTS_SPEAKING.set(false);
        msg = "idle";
        closeRec();
        exitFarFieldMode();
        closeSocket();
        queue.clear();
        fgStarted = false;
        stopForeground(true);
        stopSelf();
    }

    @Override
    public void onDestroy() {
        wantRun = false;
        running = false;
        standby = false;
        linked = false;
        level = 0f;
        TTS_SPEAKING.set(false);
        closeRec();
        exitFarFieldMode();
        closeSocket();
        releaseWakeLock();
        fgStarted = false;
        try {
            if (netCb != null) {
                ConnectivityManager cm = (ConnectivityManager) getSystemService(CONNECTIVITY_SERVICE);
                cm.unregisterNetworkCallback(netCb);
            }
        } catch (Throwable ignored) {
        }
        netCb = null;
        super.onDestroy();
    }
}
