package ua.ihor.kvartira34app;

import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.pm.PackageManager;
import android.media.AudioAttributes;
import android.media.RingtoneManager;
import android.content.ClipData;
import android.content.ContentValues;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.util.Base64;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.PermissionRequest;
import android.Manifest;
import java.util.ArrayList;
import java.util.List;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.webkit.WebResourceError;
import android.os.Handler;
import android.os.Looper;
import android.widget.Toast;

import androidx.core.content.FileProvider;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

public class MainActivity extends Activity {
    private WebView webView;
    private ValueCallback<Uri[]> fileCallback;
    private Uri cameraPhotoUri = null;
    private File cameraPhotoFile = null;
    private static final int FILE_CHOOSER = 34;
    private static final String REMOTE_URL = "https://igormykolinskyi-sketch.github.io/kvartira-34/";
    private static final String LOCAL_URL = "https://localhost/";
    private boolean captureAttempted = false;
    private PermissionRequest pendingWebPermission = null;
    private boolean fallbackLoaded = false;
    private boolean remoteFinished = false;
    private boolean injectingMigration = false;
    private String pendingMigrationJson = null;
    private final Handler handler = new Handler(Looper.getMainLooper());

    public class Bridge {
        @JavascriptInterface
        public void exit() {
            runOnUiThread(() -> finishAndRemoveTask());
        }

        @JavascriptInterface
        public void saveBase64(String name, String mime, String b64) {
            runOnUiThread(() -> saveToDownloads(name, mime, b64));
        }

        @JavascriptInterface
        public void migrate(String json) {
            runOnUiThread(() -> {
                pendingMigrationJson = json;
                loadRemote();
            });
        }

        @JavascriptInterface
        public void notify(String title, String body) {
            runOnUiThread(() -> showNotification(title, body));
        }

        @JavascriptInterface
        public String getFcmToken() {
            return getSharedPreferences("kvartira34", MODE_PRIVATE)
                    .getString("fcm_token", "");
        }

        @JavascriptInterface
        public String getFcmTokenError() {
            return getSharedPreferences("kvartira34", MODE_PRIVATE)
                    .getString("fcm_token_error", "");
        }

        @JavascriptInterface
        public void migrationDone() {
            getSharedPreferences("kvartira34", MODE_PRIVATE).edit()
                    .putBoolean("ls_migrated_v1", true).apply();
        }
    }

    private static final String NOTIFY_CHANNEL = "kvartira34_events_novib2";
    private int notifySeq = 3400;

    private void ensureNotifyChannel() {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return;
        // Старі канали могли зберегти вібрацію в системних налаштуваннях — видаляємо.
        nm.deleteNotificationChannel("kvartira34_events");
        nm.deleteNotificationChannel("kvartira34_events_novib");
        if (nm.getNotificationChannel(NOTIFY_CHANNEL) != null) return;
        NotificationChannel ch = new NotificationChannel(
                NOTIFY_CHANNEL, "Події Квартири 34", NotificationManager.IMPORTANCE_HIGH);
        ch.setDescription("Нові повідомлення, покупки, задачі та коментарі");
        ch.enableVibration(false);
        ch.setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION),
                new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_NOTIFICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build());
        nm.createNotificationChannel(ch);
    }

    private void showNotification(String title, String body) {
        try {
            ensureNotifyChannel();
            NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
            if (nm == null) return;
            Intent open = new Intent(this, MainActivity.class);
            open.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            int piFlags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= 23) piFlags |= PendingIntent.FLAG_IMMUTABLE;
            PendingIntent pi = PendingIntent.getActivity(this, 34, open, piFlags);
            int icon = getResources().getIdentifier("ic_launcher", "mipmap", getPackageName());
            if (icon == 0) icon = android.R.drawable.ic_dialog_info;
            Notification.Builder b;
            if (Build.VERSION.SDK_INT >= 26) {
                b = new Notification.Builder(this, NOTIFY_CHANNEL);
            } else {
                b = new Notification.Builder(this)
                        .setDefaults(Notification.DEFAULT_SOUND)
                        .setPriority(Notification.PRIORITY_HIGH);
            }
            Notification n = b
                    .setSmallIcon(icon)
                    .setContentTitle(title != null && !title.isEmpty() ? title : "Квартира 34")
                    .setContentText(body != null ? body : "")
                    .setStyle(new Notification.BigTextStyle().bigText(body != null ? body : ""))
                    .setContentIntent(pi)
                    .setAutoCancel(true)
                    .build();
            nm.notify(notifySeq++, n);
        } catch (Exception ignored) {
        }
    }

    private void saveToDownloads(String name, String mime, String b64) {
        try {
            byte[] data = Base64.decode(b64, Base64.DEFAULT);
            if (Build.VERSION.SDK_INT >= 29) {
                ContentValues cv = new ContentValues();
                cv.put(MediaStore.Downloads.DISPLAY_NAME, name);
                cv.put(MediaStore.Downloads.MIME_TYPE, mime);
                cv.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS);
                Uri uri = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv);
                if (uri == null) throw new IOException("insert failed");
                try (OutputStream out = getContentResolver().openOutputStream(uri)) {
                    out.write(data);
                }
            } else {
                java.io.File dir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
                if (dir != null && !dir.exists()) dir.mkdirs();
                java.io.File f = new java.io.File(dir, name);
                try (OutputStream out = new java.io.FileOutputStream(f)) {
                    out.write(data);
                }
            }
            Toast.makeText(this, "Збережено: " + name, Toast.LENGTH_LONG).show();
        } catch (Exception e) {
            Toast.makeText(this, "Не вдалося зберегти файл", Toast.LENGTH_LONG).show();
        }
    }

    private void loadRemote() {
        remoteFinished = false;
        fallbackLoaded = false;
        webView.clearCache(true);
        webView.loadUrl(REMOTE_URL + "?t=" + System.currentTimeMillis());
        handler.postDelayed(() -> {
            if (!remoteFinished && !fallbackLoaded) loadFallback();
        }, 12000);
    }

    private void loadFallback() {
        if (fallbackLoaded) return;
        fallbackLoaded = true;
        webView.loadUrl(LOCAL_URL);
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        webView = new WebView(this);
        setContentView(webView);

        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setDisplayZoomControls(false);
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);
        s.setAllowFileAccess(true);
        s.setAllowContentAccess(true);

        webView.addJavascriptInterface(new Bridge(), "AndroidBridge");
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(final PermissionRequest request) {
                runOnUiThread(() -> {
                    List<String> need = new ArrayList<>();
                    for (String r : request.getResources()) {
                        if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(r)
                                && checkSelfPermission(Manifest.permission.CAMERA)
                                        != PackageManager.PERMISSION_GRANTED)
                            need.add(Manifest.permission.CAMERA);
                        if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r)
                                && checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                                        != PackageManager.PERMISSION_GRANTED)
                            need.add(Manifest.permission.RECORD_AUDIO);
                    }
                    if (need.isEmpty()) {
                        request.grant(request.getResources());
                    } else {
                        pendingWebPermission = request;
                        requestPermissions(need.toArray(new String[0]), 36);
                    }
                });
            }

            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                if (fileCallback != null) fileCallback.onReceiveValue(null);
                fileCallback = callback;
                cameraPhotoUri = null;
                cameraPhotoFile = null;
                Intent intent;
                if (params.isCaptureEnabled()) {
                    // <input capture="environment">: params.createIntent() would
                    // open the generic file picker and lose the capture request,
                    // so launch the phone camera explicitly and give it a
                    // FileProvider Uri to write the full-size photo into.
                    try {
                        File dir = new File(getCacheDir(), "camera");
                        if (!dir.exists() && !dir.mkdirs()) throw new IOException("camera dir");
                        cameraPhotoFile = new File(dir,
                                "kvartira34-chat-" + System.currentTimeMillis() + ".jpg");
                        cameraPhotoUri = FileProvider.getUriForFile(MainActivity.this,
                                getPackageName() + ".fileprovider", cameraPhotoFile);
                        intent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
                        intent.putExtra(MediaStore.EXTRA_OUTPUT, cameraPhotoUri);
                        intent.setClipData(ClipData.newRawUri("", cameraPhotoUri));
                        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION
                                | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
                    } catch (Exception e) {
                        cameraPhotoUri = null;
                        cameraPhotoFile = null;
                        fileCallback = null;
                        return false;
                    }
                } else {
                    // No capture attribute: choose an existing photo (gallery).
                    intent = params.createIntent();
                    intent.addCategory(Intent.CATEGORY_OPENABLE);
                    intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                }
                try {
                    startActivityForResult(intent, FILE_CHOOSER);
                } catch (Exception e) {
                    if (cameraPhotoFile != null) cameraPhotoFile.delete();
                    cameraPhotoUri = null;
                    cameraPhotoFile = null;
                    fileCallback = null;
                    return false;
                }
                return true;
            }
        });
        webView.setDownloadListener((url, userAgent, contentDisposition, mimeType, contentLength) -> {
            if (url != null && url.startsWith("blob:")) {
                String name = "kvartira34-export.json";
                String js = "fetch(" + org.json.JSONObject.quote(url) + ").then(r=>r.blob()).then(b=>{"
                        + "var fr=new FileReader();fr.onload=function(){"
                        + "AndroidBridge.saveBase64(" + org.json.JSONObject.quote(name) + ", b.type||'application/json',"
                        + "String(fr.result).split(',')[1]);};fr.readAsDataURL(b);});";
                webView.evaluateJavascript(js, null);
            }
        });
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                String host = request.getUrl().getHost();
                String reqPath = request.getUrl().getPath();
                // OTA shell: content updates itself from GitHub Pages, so the
                // mandatory APK-update modal in the page must not trigger.
                if ("raw.githubusercontent.com".equals(host) && reqPath != null
                        && reqPath.endsWith("/version.json")) {
                    String body = "{\"version\":\"ota\",\"versionCode\":0}";
                    return new WebResourceResponse("application/json", "UTF-8",
                            new ByteArrayInputStream(body.getBytes(StandardCharsets.UTF_8)));
                }
                if ("localhost".equals(host)) {
                    String path = request.getUrl().getPath();
                    if (path == null || path.equals("/") || path.equals("/index.html")) {
                        path = "/index.html";
                    }
                    String assetPath = "public" + path;
                    try {
                        InputStream in = getAssets().open(assetPath);
                        String mime = "application/octet-stream";
                        if (path.endsWith(".html")) mime = "text/html";
                        else if (path.endsWith(".js")) mime = "application/javascript";
                        else if (path.endsWith(".css")) mime = "text/css";
                        else if (path.endsWith(".json")) mime = "application/json";
                        else if (path.endsWith(".png")) mime = "image/png";
                        else if (path.endsWith(".jpg") || path.endsWith(".jpeg")) mime = "image/jpeg";
                        else if (path.endsWith(".webp")) mime = "image/webp";
                        else if (path.endsWith(".svg")) mime = "image/svg+xml";
                        return new WebResourceResponse(mime, "UTF-8", in);
                    } catch (IOException e) {
                        return new WebResourceResponse("text/plain", "UTF-8", 404, "Not Found",
                                null, new ByteArrayInputStream("404".getBytes(StandardCharsets.UTF_8)));
                    }
                }
                return super.shouldInterceptRequest(view, request);
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                super.onReceivedError(view, request, error);
                if (request.isForMainFrame() && request.getUrl().toString().contains("github.io")) {
                    loadFallback();
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request,
                                            WebResourceResponse errorResponse) {
                super.onReceivedHttpError(view, request, errorResponse);
                if (request.isForMainFrame() && request.getUrl().toString().contains("github.io")
                        && errorResponse.getStatusCode() >= 400) {
                    loadFallback();
                }
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                view.evaluateJavascript(
                    "window.Capacitor = window.Capacitor || {Plugins:{App:{exitApp:function(){AndroidBridge.exit();}}}};",
                    null);
                if (url != null && url.contains("github.io")) {
                    remoteFinished = true;
                    if (pendingMigrationJson != null && !injectingMigration) {
                        injectingMigration = true;
                        String js = "(function(){try{"
                            + "if(!localStorage.getItem('kvartira34-html-v1')){"
                            + "var d=JSON.parse(" + org.json.JSONObject.quote(pendingMigrationJson) + ");"
                            + "var any=false;for(var k in d){localStorage.setItem(k,d[k]);any=true;}"
                            + "AndroidBridge.migrationDone();if(any)location.reload();"
                            + "}else{AndroidBridge.migrationDone();}"
                            + "}catch(e){AndroidBridge.migrationDone();}})();";
                        view.evaluateJavascript(js, null);
                    }
                } else if (url != null && url.startsWith(LOCAL_URL)
                        && !captureAttempted && !fallbackLoaded) {
                    // First launch of OTA shell: capture localStorage from the
                    // old https://localhost origin, then load the remote page.
                    captureAttempted = true;
                    view.evaluateJavascript(
                        "(function(){try{var o={};for(var i=0;i<localStorage.length;i++){"
                        + "var k=localStorage.key(i);o[k]=localStorage.getItem(k);}"
                        + "AndroidBridge.migrate(JSON.stringify(o));}"
                        + "catch(e){AndroidBridge.migrate('{}');}})();", null);
                }
            }
        });

        ensureNotifyChannel();
        fetchFcmToken(0);
        List<String> perms = new ArrayList<>();
        String[] wanted = Build.VERSION.SDK_INT >= 33
                ? new String[]{Manifest.permission.POST_NOTIFICATIONS,
                        Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO,
                        Manifest.permission.READ_MEDIA_IMAGES,
                        Manifest.permission.READ_MEDIA_VIDEO}
                : new String[]{Manifest.permission.CAMERA,
                        Manifest.permission.RECORD_AUDIO,
                        Manifest.permission.READ_EXTERNAL_STORAGE};
        for (String perm : wanted) {
            if (checkSelfPermission(perm) != PackageManager.PERMISSION_GRANTED)
                perms.add(perm);
        }
        if (!perms.isEmpty())
            requestPermissions(perms.toArray(new String[0]), 35);

        boolean migrated = getSharedPreferences("kvartira34", MODE_PRIVATE)
                .getBoolean("ls_migrated_v1", false);
        if (migrated) {
            loadRemote();
        } else {
            // Capture old-origin localStorage first; onPageFinished then
            // switches to the remote OTA page (fallback: stays local).
            webView.loadUrl(LOCAL_URL);
        }
    }

    private void fetchFcmToken(int attempt) {
        try {
            com.google.firebase.messaging.FirebaseMessaging.getInstance().getToken()
                .addOnSuccessListener(token -> getSharedPreferences("kvartira34", MODE_PRIVATE)
                    .edit().putString("fcm_token", token)
                    .remove("fcm_token_error").apply())
                .addOnFailureListener(e -> {
                    getSharedPreferences("kvartira34", MODE_PRIVATE).edit()
                        .putString("fcm_token_error",
                            e.getClass().getSimpleName() + ": " + e.getMessage())
                        .apply();
                    if (attempt < 10)
                        handler.postDelayed(() -> fetchFcmToken(attempt + 1),
                                Math.min(60000, 5000L * (attempt + 1)));
                });
        } catch (Exception e) {
            getSharedPreferences("kvartira34", MODE_PRIVATE).edit()
                .putString("fcm_token_error",
                    e.getClass().getSimpleName() + ": " + e.getMessage())
                .apply();
            if (attempt < 10)
                handler.postDelayed(() -> fetchFcmToken(attempt + 1),
                        Math.min(60000, 5000L * (attempt + 1)));
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        // Токен міг з'явитись/оновитись, поки програма була у фоні.
        fetchFcmToken(0);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions,
                                           int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == 36 && pendingWebPermission != null) {
            boolean ok = grantResults.length > 0;
            for (int g : grantResults)
                if (g != PackageManager.PERMISSION_GRANTED) ok = false;
            if (ok) pendingWebPermission.grant(pendingWebPermission.getResources());
            else pendingWebPermission.deny();
            pendingWebPermission = null;
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == FILE_CHOOSER && fileCallback != null) {
            Uri[] results = null;
            if (cameraPhotoUri != null) {
                // Back from the camera: the photo is in our FileProvider file
                // (the result Intent usually carries no Uri in this mode).
                if (resultCode == RESULT_OK && cameraPhotoFile != null
                        && cameraPhotoFile.exists() && cameraPhotoFile.length() > 0) {
                    results = new Uri[]{cameraPhotoUri};
                } else if (resultCode == RESULT_OK && data != null && data.getData() != null) {
                    results = new Uri[]{data.getData()};
                } else if (cameraPhotoFile != null) {
                    cameraPhotoFile.delete();
                }
                cameraPhotoUri = null;
                cameraPhotoFile = null;
            } else if (resultCode == RESULT_OK && data != null) {
                if (data.getClipData() != null) {
                    int n = data.getClipData().getItemCount();
                    results = new Uri[n];
                    for (int i = 0; i < n; i++) results[i] = data.getClipData().getItemAt(i).getUri();
                } else if (data.getData() != null) {
                    results = new Uri[]{data.getData()};
                }
            }
            fileCallback.onReceiveValue(results);
            fileCallback = null;
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        if (webView != null) webView.saveState(outState);
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onDestroy() {
        if (webView != null) {
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }
}
