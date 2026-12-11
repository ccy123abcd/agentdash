package com.agentdash.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.ImageFormat;
import android.graphics.Rect;
import android.graphics.YuvImage;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.Image;
import android.media.ImageReader;
import android.os.Build;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.util.Size;

import java.io.ByteArrayOutputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;

/**
 * 手机摄像头 → 电脑 的推流服务。
 *
 * 走 Camera2 的 ImageReader（不预览，省电），拿 YUV 转 NV21 再压 JPEG，
 * 用一条 TCP 长连接按「4 字节长度 + JPEG」往电脑 8868 端口推。
 * 电脑那边（cam_bridge.py）只留最新一帧，转成 MJPEG 给 OBS 当摄像头。
 *
 * 用前台服务是为了熄屏 / 切后台也能继续推，不然系统几秒就把相机收走。
 */
public class CamService extends Service {

    public static final String ACTION_START = "cam.start";
    public static final String ACTION_STOP = "cam.stop";
    public static final String ACTION_FLIP = "cam.flip";
    public static final String EXTRA_HOST = "host";
    /** v1.61：桥握手 token，连接首包发给 PC 验证（鉴权加固） */
    public static final String EXTRA_TOKEN = "auth_token";

    public static final int PORT = 8868;

    /** 给页面查状态用（Bridge 直接读这几个静态字段） */
    public static volatile boolean running = false;
    public static volatile String msg = "idle";
    public static volatile int which = 1;          // 0 后置，1 前置（默认前置）
    /** 当前实际推流的目标主机（USB 优先，失败才退到 WiFi） */
    public static volatile String activeHost = "";
    /** v1.03：discover() 拿到新电脑 IP 后放这里，发送线程下一帧前并进候选表 */
    public static volatile String pendingHosts = "";
    /** v1.05：深度待机中（相机已关、不采图不耗电，但服务还活着等电脑唤醒）。
     *  给 Bridge/页面查状态用；区分"用户主动关"(running=false 且 stopped)和"临时休眠"。 */
    public static volatile boolean deepStandby = false;

    /** 只记首选地址，不在这里碰 socket —— 网络操作全部留在 sendThread 上做。 */
    public static void preferHost(String ip) {
        if (ip != null && ip.trim().length() > 0) pendingHosts = ip.trim();
    }

    private static final String CH_ID = "agentdash_cam";
    private static final int CH_NOTE = 0x0CA1;
    /** 连不上时逐个试候选主机，每个给 1.2 秒；全失败就等下一帧再试 */
    private static final int CONNECT_TIMEOUT_MS = 1200;
    /** 已经退到备用链路后，每隔这么久回头试一次首选（USB） */
    private static final long REPREFER_MS = 60000L;
    /** v1.05 省电：连续这么久没有任何一帧成功推给电脑 → 关相机进深度待机。
     *  用户拍板 10 分钟：够短到晚上关机后一晚上不烧相机，够长到不误伤重启 WiFi 抖动。 */
    private static final long DEEP_STANDBY_MS = 10 * 60 * 1000L;
    /** v1.05：深度待机时的兜底自检周期（3 分钟）。主力唤醒靠电脑端 adb push host；
     *  这个是"电脑起来了但没 push / adb 未授权"时的最后兜底，一次 connect 约 1.2s，可忽略。 */
    private static final long DEEP_PROBE_MS = 3 * 60 * 1000L;

    private String host = "";
    /** 候选主机列表，顺序即优先级：USB → WiFi → 其它 */
    private volatile String[] hosts = new String[0];
    private volatile int hostIdx = 0;
    private volatile long repreferAt = 0;
    /** v0.45：连不上电脑时指数退避（1s→2s→4s→…→30s）。
     *  原来每出一帧就对每个候选主机 connect 一次，断网时会把 CPU / 网络栈烧满。 */
    private volatile long nextRetryAt = 0;
    private volatile int backoffMs = 0;
    private HandlerThread camThread, sendThread;
    private Handler camHandler, sendHandler;
    private CameraDevice device;
    private CameraCaptureSession session;
    private ImageReader reader;
    private int width = 640, height = 480;

    /** 待发队列只留 2 帧：网络慢就丢旧的，不堆内存 */
    private final ArrayBlockingQueue<byte[]> queue = new ArrayBlockingQueue<>(2);
    private volatile long lastFrameAt = 0;
    /** v1.05：最后一帧成功推给电脑的时刻。深度待机判定就看它。 */
    private volatile long lastSentAt = 0;
    /** v1.05：第一次尝试推流的时刻，作为"从没成功过"时的计时起点。 */
    private volatile long firstTryAt = 0;
    /** v1.05：深度待机时的下一次兜底自检时刻。 */
    private volatile long nextProbeAt = 0;
    private Socket sock;
    private OutputStream out;
    /** v1.61：连接首包发给 PC 的握手 token（AGENTAUTH <token>\n） */
    private volatile String authToken = "";

    public static String stateJson() {
        return "{\"on\":" + running + ",\"standby\":" + deepStandby + ",\"cam\":" + which
                + ",\"host\":\"" + activeHost + "\""
                + ",\"msg\":\"" + msg.replace("\"", "'") + "\"}";
    }

    /** 把 "192.168.42.x,192.168.1.1" 拆成候选列表（去重、去空） */
    /** v1.62：从 App 偏好里取这台电脑的 token（键名与 MainActivity 的 KEY_TOKEN 一致）。 */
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
        // v1.16：先建局部数组再赋值，避免读 hosts[0] 时字段已被别处换掉
        String[] nh = list.toArray(new String[0]);
        hosts = nh;
        host = nh[0];
        hostIdx = 0;
        repreferAt = 0;
        activeHost = "";
        msg = "hosts:" + nh.length;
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
        if (ACTION_FLIP.equals(act)) {
            which = which == 0 ? 1 : 0;
            restartCamera();
            return START_STICKY;
        }
        if (intent != null && intent.hasExtra(EXTRA_HOST)) {
            String h = intent.getStringExtra(EXTRA_HOST);
            if (h != null && h.trim().length() > 0) setHosts(h);
        }
        if (intent != null && intent.hasExtra(EXTRA_TOKEN)) {
            String t = intent.getStringExtra(EXTRA_TOKEN);
            authToken = t == null ? "" : t.trim();
        }
        // v1.62：同 MicService —— 被 adb / 开机跳板拉起时没有 EXTRA_TOKEN，
        // 空 token 就不会发 AGENTAUTH 握手，桥按老 APK 拒收。这里从 App 偏好兜底。
        if (authToken == null || authToken.length() == 0) {
            String h = (activeHost != null && activeHost.length() > 0) ? activeHost
                    : (host != null && host.length() > 0 ? host
                       : (hosts.length > 0 ? hosts[0] : ""));
            authToken = savedToken(h);
        }
        // v1.05：能走到这里说明是"开"语义（STOP/FLIP 已在上面 return）。
        // 电脑端 adb 唤起 / discover 推新 IP 都算"电脑回来了"：退出深度待机、恢复通知文案。
        if (deepStandby) {
            deepStandby = false;
            lastSentAt = System.currentTimeMillis();
            msg = "wake";
        }
        startForegroundNote();
        // 深度待机时我把相机 close 了、running 置 false，所以这里会重新 openCamera。
        if (!running) startCamera();
        updateNote();
        return START_STICKY;
    }

    // ---------------------------------------------------------------- 通知

    private void startForegroundNote() {
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel ch = new NotificationChannel(
                    CH_ID, "摄像头推流", NotificationManager.IMPORTANCE_LOW);
            ch.setShowBadge(false);
            nm.createNotificationChannel(ch);
        }
        startForeground(CH_NOTE, buildNote());
    }

    /** v1.05：通知文案分两态 —— 真在推 / 深度待机（电脑关机，相机已关不耗电）。 */
    private Notification buildNote() {
        Notification.Builder b = Build.VERSION.SDK_INT >= 26
                ? new Notification.Builder(this, CH_ID)
                : new Notification.Builder(this);
        if (deepStandby) {
            b.setContentTitle("摄像头待机中 · 电脑离线")
                    .setContentText("相机已关不耗电 · 电脑开机后自动恢复推流");
        } else {
            b.setContentTitle("手机摄像头正在推给电脑")
                    .setContentText("关掉这个服务：回到看板点「关」");
        }
        b.setSmallIcon(android.R.drawable.ic_menu_camera).setOngoing(true);
        return b.build();
    }

    private void updateNote() {
        try {
            NotificationManager nm =
                    (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
            nm.notify(CH_NOTE, buildNote());
        } catch (Throwable ignored) {
        }
    }

    // ---------------------------------------------------------------- 相机

    private void startCamera() {
        if (camThread == null) {
            camThread = new HandlerThread("cam");
            camThread.start();
            camHandler = new Handler(camThread.getLooper());
        }
        if (sendThread == null) {
            sendThread = new HandlerThread("cam-send");
            sendThread.start();
            sendHandler = new Handler(sendThread.getLooper());
            sendHandler.post(senderLoop);
        }
        openCamera();
    }

    private String pickCameraId() {
        CameraManager mgr = (CameraManager) getSystemService(Context.CAMERA_SERVICE);
        try {
            String fallback = null;
            for (String id : mgr.getCameraIdList()) {
                CameraCharacteristics c = mgr.getCameraCharacteristics(id);
                Integer facing = c.get(CameraCharacteristics.LENS_FACING);
                if (facing == null) continue;
                if (fallback == null) fallback = id;
                if (which == 1 && facing == CameraCharacteristics.LENS_FACING_FRONT) return id;
                if (which == 0 && facing == CameraCharacteristics.LENS_FACING_BACK) return id;
            }
            return fallback;
        } catch (Exception e) {
            return null;
        }
    }

    private void openCamera() {
        CameraManager mgr = (CameraManager) getSystemService(Context.CAMERA_SERVICE);
        String id = pickCameraId();
        if (id == null) {
            fail("找不到摄像头");
            return;
        }
        try {
            CameraCharacteristics ch = mgr.getCameraCharacteristics(id);
            StreamConfigurationMap map =
                    ch.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
            Size best = null;
            if (map != null) {
                for (Size s : map.getOutputSizes(ImageFormat.YUV_420_888)) {
                    // 优先 16:9 且宽度接近 640，退而求其次选 4:3 640×480
                    if (s.getWidth() == 640 && s.getHeight() == 360) { best = s; break; }
                    if (best == null && s.getWidth() == 640 && s.getHeight() == 480) best = s;
                }
            }
            if (best == null) best = new Size(640, 480);
            width = best.getWidth();
            height = best.getHeight();

            reader = ImageReader.newInstance(width, height, ImageFormat.YUV_420_888, 2);
            reader.setOnImageAvailableListener(onImage, camHandler);

            if (Build.VERSION.SDK_INT >= 23
                    && checkSelfPermission(android.Manifest.permission.CAMERA)
                    != PackageManager.PERMISSION_GRANTED) {
                fail("没有摄像头权限");
                return;
            }
            msg = "opening";
            mgr.openCamera(id, deviceCb, camHandler);
        } catch (Exception e) {
            fail("打开失败: " + e.getClass().getSimpleName());
        }
    }

    private final CameraDevice.StateCallback deviceCb = new CameraDevice.StateCallback() {
        @Override
        public void onOpened(CameraDevice cam) {
            device = cam;
            try {
                final CaptureRequest.Builder req =
                        cam.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
                req.addTarget(reader.getSurface());
                req.set(CaptureRequest.CONTROL_AE_MODE,
                        CaptureRequest.CONTROL_AE_MODE_ON);
                if (Build.VERSION.SDK_INT >= 23) {
                    req.set(CaptureRequest.CONTROL_AF_MODE,
                            CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE);
                }
                List<android.view.Surface> targets = new ArrayList<>();
                targets.add(reader.getSurface());
                cam.createCaptureSession(targets, new CameraCaptureSession.StateCallback() {
                    @Override
                    public void onConfigured(CameraCaptureSession s) {
                        session = s;
                        try {
                            s.setRepeatingRequest(req.build(), null, camHandler);
                            running = true;
                            msg = "running";
                        } catch (Exception e) {
                            fail("预览启动失败");
                        }
                    }

                    @Override
                    public void onConfigureFailed(CameraCaptureSession s) {
                        fail("会话配置失败");
                    }
                }, camHandler);
            } catch (Exception e) {
                fail("创建请求失败");
            }
        }

        @Override
        public void onDisconnected(CameraDevice cam) {
            cam.close();
            device = null;
            running = false;
            msg = "disconnected";
        }

        @Override
        public void onError(CameraDevice cam, int error) {
            cam.close();
            device = null;
            fail("相机错误 " + error);
        }
    };

    private final ImageReader.OnImageAvailableListener onImage =
            new ImageReader.OnImageAvailableListener() {
                @Override
                public void onImageAvailable(ImageReader r) {
                    Image img = null;
                    try {
                        img = r.acquireLatestImage();
                        if (img == null) return;
                        long now = System.currentTimeMillis();
                        if (now - lastFrameAt < 80) return;   // 最多 ~12fps，别把手机烤了
                        lastFrameAt = now;

                        byte[] nv21 = toNv21(img, width, height);
                        ByteArrayOutputStream bos = new ByteArrayOutputStream(64 * 1024);
                        new YuvImage(nv21, ImageFormat.NV21, width, height, null)
                                .compressToJpeg(new Rect(0, 0, width, height), 55, bos);
                        byte[] jpeg = bos.toByteArray();
                        if (!queue.offer(jpeg)) {      // 满了就丢最旧的
                            queue.poll();
                            queue.offer(jpeg);
                        }
                    } catch (Throwable t) {
                        // 单帧失败不致命，继续
                    } finally {
                        if (img != null) img.close();
                    }
                }
            };

    /** YUV_420_888 → NV21（YuvImage 只吃 NV21） */
    private static byte[] toNv21(Image image, int w, int h) {
        byte[] out = new byte[w * h * 3 / 2];
        Image.Plane[] p = image.getPlanes();
        ByteBuffer yB = p[0].getBuffer();
        ByteBuffer uB = p[1].getBuffer();
        ByteBuffer vB = p[2].getBuffer();
        int yStride = p[0].getRowStride();
        int uvStride = p[1].getRowStride();
        int uvPixel = p[1].getPixelStride();

        int pos = 0;
        for (int row = 0; row < h; row++) {
            int base = row * yStride;
            for (int col = 0; col < w; col++) out[pos++] = yB.get(base + col);
        }
        for (int row = 0; row < h / 2; row++) {
            for (int col = 0; col < w / 2; col++) {
                int i = row * uvStride + col * uvPixel;
                out[pos++] = vB.get(i);
                out[pos++] = uB.get(i);
            }
        }
        return out;
    }

    // ---------------------------------------------------------------- 发送

    private final Runnable senderLoop = new Runnable() {
        @Override
        public void run() {
            firstTryAt = System.currentTimeMillis();
            while (true) {
                // v1.05 深度待机：相机已 close、没有新帧。这里只做极低频兜底自检。
                // 主力唤醒是电脑端 adb 带 host 拉起（走 onStartCommand，秒级）；
                // 这个 3 分钟自检只是"电脑起来了但没 push"的最后兜底，一次 connect ~1.2s。
                if (deepStandby) {
                    long nowProbe = System.currentTimeMillis();
                    if (hosts.length > 0 && nowProbe >= nextProbeAt) {
                        nextProbeAt = nowProbe + DEEP_PROBE_MS;
                        if (ensureSocket()) {
                            deepStandby = false;
                            lastSentAt = nowProbe;
                            msg = "wake probe";
                            camHandler.post(new Runnable() {
                                @Override public void run() { openCamera(); }
                            });
                            updateNote();
                        }
                    }
                    try {
                        Thread.sleep(1000);
                    } catch (InterruptedException e) {
                        return;
                    }
                    continue;
                }

                byte[] jpeg;
                try {
                    jpeg = queue.poll(1, TimeUnit.SECONDS);
                } catch (InterruptedException e) {
                    return;
                }
                if (jpeg == null) continue;
                if (hosts.length == 0) continue;

                // v1.03：USB 共享起来后 discover 推来的新地址，先并进候选表再发这一帧。
                // 只把新地址提到队首，保留原有 WiFi 等兜底；顺手断旧 socket 逼它重连。
                String pref = pendingHosts;
                if (pref.length() > 0) {
                    pendingHosts = "";
                    StringBuilder sb = new StringBuilder(pref);
                    for (String h : hosts) {
                        if (!h.equals(pref)) sb.append(',').append(h);
                    }
                    setHosts(sb.toString());
                    closeSocket();
                    backoffMs = 0;
                    nextRetryAt = 0;
                    msg = "prefer " + pref;
                }

                // 已经退到备用链路：隔一分钟回头试一次首选（USB），通了就自动切回去
                long nowMs = System.currentTimeMillis();
                // v0.45：退避期内只丢帧，不再发起 connect（原来每帧重连会烧满 CPU）
                if (nowMs < nextRetryAt) continue;
                if (hostIdx != 0 && nowMs >= repreferAt) {
                    closeSocket();
                    hostIdx = 0;
                    // v1.16：hosts 可能已被主线程换空，别直接取 [0]
                    String[] hsP = hosts;
                    host = hsP.length > 0 ? hsP[0] : "";
                    msg = "retry preferred " + host;
                }

                if (!ensureSocket()) {
                    if (hostIdx == 0 && repreferAt == 0) repreferAt = nowMs + REPREFER_MS;
                    // v0.45：1s→2s→4s→…→30s，成功发帧后清零
                    backoffMs = backoffMs == 0 ? 1000 : Math.min(backoffMs * 2, 30000);
                    nextRetryAt = System.currentTimeMillis() + backoffMs;
                    // v1.05：连续 10 分钟没成功推过一帧 → 电脑多半关机了，关相机省电。
                    // lastSentAt 为 0 表示从没成功过，也按"进待机前的最后一次尝试"计时，
                    // 用 firstTryAt 兜底，避免开机就连不上时永远不进待机。
                    long since = lastSentAt > 0 ? lastSentAt : firstTryAt;
                    if (since > 0 && nowMs - since >= DEEP_STANDBY_MS) enterDeepStandby();
                    continue;
                }
                try {
                    out.write(new byte[]{
                            (byte) (jpeg.length >>> 24), (byte) (jpeg.length >>> 16),
                            (byte) (jpeg.length >>> 8), (byte) jpeg.length});
                    out.write(jpeg);
                    out.flush();
                    lastSentAt = System.currentTimeMillis();   // v1.05：成功推一帧，重置待机计时
                    backoffMs = 0;              // v0.45：链路恢复，退避清零
                    nextRetryAt = 0;
                } catch (Exception e) {
                    // 这条链路断了：下一帧自动换下一个候选主机
                    closeSocket();
                    // v1.16：先快照，避免 hosts 被换掉后 %0 或越界
                    String[] hs = hosts;
                    if (hs.length > 0) hostIdx = (hostIdx + 1) % hs.length;
                    host = hs.length > 0 ? hs[hostIdx] : "";
                    repreferAt = System.currentTimeMillis() + REPREFER_MS;
                    msg = "failover -> " + host;
                }
            }
        }
    };

    /** 按优先级依次尝试候选主机；连上哪个就记住哪个 */
    private boolean ensureSocket() {
        if (sock != null && !sock.isClosed() && sock.isConnected()) return true;
        closeSocket();
        // v1.16：hosts 会被主线程 setHosts() 整组替换，必须先快照再遍历（同 MicService）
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
                // 用 flush 保证握手行单独成包，别和第一帧 JPEG 粘在一起。
                String tok = authToken;
                if (tok != null && tok.length() > 0) {
                    out.write(("AGENTAUTH " + tok + "\n").getBytes("UTF-8"));
                    out.flush();
                }
                hostIdx = i;
                host = h;
                activeHost = h;
                msg = "linked " + h;
                if (i != 0) repreferAt = System.currentTimeMillis() + REPREFER_MS;
                return true;
            } catch (Exception e) {
                // 这个候选不通，试下一个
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

    // ---------------------------------------------------------------- 收尾

    private void restartCamera() {
        closeCamera();
        running = false;
        msg = "restarting";
        camHandler.postDelayed(new Runnable() {
            @Override
            public void run() {
                openCamera();
            }
        }, 350);
    }

    private void closeCamera() {
        try {
            if (session != null) session.close();
        } catch (Exception ignored) {
        }
        session = null;
        try {
            if (device != null) device.close();
        } catch (Exception ignored) {
        }
        device = null;
        try {
            if (reader != null) reader.close();
        } catch (Exception ignored) {
        }
        reader = null;
    }

    /** v1.05：进深度待机——关掉相机硬件（耗电发热大头），服务本身留着等电脑唤醒。
     *  与 MicService v0.49 的待机对称：连上才采集，断线够久就停，不空转烧电。 */
    private void enterDeepStandby() {
        if (deepStandby) return;
        deepStandby = true;
        running = false;
        msg = "deep standby";
        nextProbeAt = System.currentTimeMillis() + DEEP_PROBE_MS;
        closeCamera();          // 关 session + device + reader，相机传感器真正断电
        closeSocket();
        queue.clear();
        android.util.Log.i("AgentDashCam", "deep standby: camera closed (pc offline 10min)");
        updateNote();
    }

    private void fail(String why) {
        msg = "error:" + why;
        running = false;
    }

    private void stopAll() {
        running = false;
        deepStandby = false;
        msg = "idle";
        closeCamera();
        closeSocket();
        queue.clear();
        stopForeground(true);
        stopSelf();
    }

    @Override
    public void onDestroy() {
        stopAll();
        super.onDestroy();
    }
}
