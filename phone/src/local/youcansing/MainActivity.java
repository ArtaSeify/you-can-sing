package local.youcansing;

import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.media.AudioDeviceCallback;
import android.media.AudioDeviceInfo;
import android.media.AudioManager;
import android.net.Uri;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.MimeTypeMap;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.json.JSONArray;
import org.json.JSONObject;

/** Shows the app's pages, and gives them storage, the PC, and the phone's files. */
public final class MainActivity extends Activity {
    // An address set aside for apps' own pages; requests to it never leave the phone.
    private static final String HOME = "https://appassets.androidplatform.net";
    private static final Pattern SONG_FILE = Pattern.compile("/api/songs/(" + Songs.ID + ")/(audio/(?:vocals|backing)|cover|sheet)");
    private static final int ASK_MICROPHONE = 1;
    private static final int PICK = 2;

    private final ExecutorService work = Executors.newCachedThreadPool();
    private final ExecutorService uploads = Executors.newSingleThreadExecutor();
    private WebView web;
    private AudioManager audio;
    private Pc pc;
    private Songs songs;
    private Updater updater;
    private PermissionRequest microphone;
    private int pickTicket;
    private String pickPath;
    private boolean loaded;
    private String started = ""; // a connect link that opened the app, until the page asks for it
    private List<Uri> shared = new ArrayList<>();
    private int sending;

    private final AudioDeviceCallback devices = new AudioDeviceCallback() {
        @Override public void onAudioDevicesAdded(AudioDeviceInfo[] added) { changed(); }
        @Override public void onAudioDevicesRemoved(AudioDeviceInfo[] removed) { changed(); }
        private void changed() { run("window.phoneDevices?.()"); }
    };

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        pc = new Pc(new File(getFilesDir(), "pc-link.json"));
        songs = new Songs(new File(getFilesDir(), "songs"), pc);
        new File(getFilesDir(), "saved").mkdirs();
        updater = new Updater(this, why -> run("phoneSays(" + JSONObject.quote(why) + ")"));
        audio = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
        setVolumeControlStream(AudioManager.STREAM_MUSIC);

        web = new WebView(this);
        web.setBackgroundColor(getColor(R.color.ground));
        setContentView(web);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        web.addJavascriptInterface(new Bridge(), "Phone");
        web.setWebViewClient(new Pages());
        web.setWebChromeClient(new Chrome());
        audio.registerAudioDeviceCallback(devices, null);
        if (state == null) handle(getIntent());
        web.loadUrl(HOME + "/index.html");
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        handle(intent);
        if (loaded) run("window.phoneStarted?.()");
    }

    private void handle(Intent intent) {
        String action = intent.getAction();
        if (Intent.ACTION_VIEW.equals(action) && intent.getData() != null) {
            started = intent.getData().toString();
        } else if (Intent.ACTION_SEND.equals(action)) {
            Uri one = intent.getParcelableExtra(Intent.EXTRA_STREAM);
            if (isShared(one)) shared.add(one);
        } else if (Intent.ACTION_SEND_MULTIPLE.equals(action)) {
            List<Uri> many = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
            if (many != null) for (Uri each : many) if (isShared(each)) shared.add(each);
        }
    }

    /** Another app may only hand over files of its own, not point at the ones this app keeps private. */
    private static boolean isShared(Uri file) { return file != null && "content".equals(file.getScheme()); }

    @Override
    protected void onDestroy() {
        audio.unregisterAudioDeviceCallback(devices);
        updater.close();
        web.destroy();
        work.shutdownNow();
        uploads.shutdown();
        super.onDestroy();
    }

    @Override
    @SuppressWarnings("deprecation") // the newer way needs a newer Android
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else moveTaskToBack(true);
    }

    private void run(String script) {
        runOnUiThread(() -> {
            if (!isDestroyed()) web.evaluateJavascript(script, null);
        });
    }

    private void reply(int ticket, int status, String text) {
        run("phoneReply(" + ticket + "," + status + "," + JSONObject.quote(text) + ")");
    }

    // --- Pages

    private static WebResourceResponse respond(int status, String reason, String type, InputStream body) {
        boolean text = type.startsWith("text/") || type.endsWith("json");
        Map<String, String> headers = new HashMap<>();
        headers.put("Cache-Control", "no-store");
        headers.put("X-Content-Type-Options", "nosniff");
        headers.put("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
            + "object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'");
        return new WebResourceResponse(type, text ? "utf-8" : null, status, reason, headers, body);
    }

    private static WebResourceResponse problem(int status, String reason) {
        return respond(status, reason, "text/plain", new ByteArrayInputStream(new byte[0]));
    }

    private final class Pages extends WebViewClient {
        @Override
        public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
            Uri url = request.getUrl();
            if (!url.toString().startsWith(HOME + "/")) return problem(403, "Not allowed");
            String path = url.getPath();
            try {
                Matcher song = SONG_FILE.matcher(path);
                if (song.matches()) {
                    String query = url.getEncodedQuery();
                    File file = songs.get(song.group(1), song.group(2) + (query == null ? "" : "?" + query));
                    if (file == null) return problem(404, "Not found");
                    return respond(200, "OK", type(file.getName()), new FileInputStream(file));
                }
                return respond(200, "OK", type(path), getAssets().open("web" + path));
            } catch (Pc.Away e) {
                return problem(503, "PC away");
            } catch (java.net.SocketException | java.net.SocketTimeoutException e) {
                return problem(503, "PC away");
            } catch (Exception e) {
                return problem(404, "Not found");
            }
        }

        private String type(String name) {
            if (name.equals("cover")) return "image/*";
            switch (name.substring(name.lastIndexOf('.') + 1)) {
                case "html": return "text/html";
                case "js": return "text/javascript";
                case "css": return "text/css";
                case "svg": return "image/svg+xml";
                case "ogg": return "audio/ogg";
                default: return "application/octet-stream";
            }
        }

        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            if (request.getUrl().toString().startsWith(HOME + "/")) return false;
            try {
                if ("https".equals(request.getUrl().getScheme())) startActivity(new Intent(Intent.ACTION_VIEW, request.getUrl()));
            } catch (ActivityNotFoundException ignored) {
                // No browser on this phone.
            }
            return true;
        }

        @Override public void onPageFinished(WebView view, String url) { loaded = true; }
    }

    private final class Chrome extends WebChromeClient {
        @Override
        public void onPermissionRequest(PermissionRequest request) {
            boolean ours = request.getOrigin().toString().replaceAll("/$", "").equals(HOME)
                && request.getResources().length == 1
                && request.getResources()[0].equals(PermissionRequest.RESOURCE_AUDIO_CAPTURE);
            if (!ours) {
                request.deny();
            } else if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                request.grant(request.getResources());
            } else {
                if (microphone != null) microphone.deny();
                microphone = request;
                requestPermissions(new String[] {Manifest.permission.RECORD_AUDIO}, ASK_MICROPHONE);
            }
        }

        @Override public void onPermissionRequestCanceled(PermissionRequest request) { microphone = null; }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        if (code != ASK_MICROPHONE || microphone == null) return;
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) microphone.grant(microphone.getResources());
        else microphone.deny();
        microphone = null;
    }

    // --- Files from the phone

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        if (code != PICK || pickPath == null) return;
        List<Uri> picked = new ArrayList<>();
        if (result == RESULT_OK && data != null) {
            ClipData many = data.getClipData();
            if (many != null) for (int i = 0; i < many.getItemCount(); i++) picked.add(many.getItemAt(i).getUri());
            else if (data.getData() != null) picked.add(data.getData());
        }
        int ticket = pickTicket;
        send(picked, pickPath, answers -> reply(ticket, 200, answers));
        pickPath = null;
    }

    private interface Answers { void are(String json); }

    /** Sends files one after another; the answers are a list of {status, text}. */
    private void send(List<Uri> files, String path, Answers done) {
        sending(files.size());
        uploads.execute(() -> {
            JSONArray answers = new JSONArray();
            for (Uri file : files) {
                Pc.Reply reply = pc.upload(path, nameOf(file), () -> {
                    InputStream in = getContentResolver().openInputStream(file);
                    if (in == null) throw new IOException("can't read");
                    return in;
                });
                try {
                    answers.put(new JSONObject().put("status", reply.status).put("text", reply.text));
                } catch (org.json.JSONException e) {
                    throw new AssertionError(e);
                }
                sending(-1);
            }
            done.are(answers.toString());
        });
    }

    private void sending(int change) {
        runOnUiThread(() -> {
            sending += change;
            run("window.phoneSending?.(" + sending + ")");
        });
    }

    private String nameOf(Uri file) {
        String name = null;
        try (Cursor row = getContentResolver().query(file, new String[] {OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (row != null && row.moveToFirst()) name = row.getString(0);
        } catch (Exception ignored) {
            // Some apps don't say what their files are called.
        }
        if (name == null || name.isEmpty()) name = "Song";
        if (!name.matches(".*\\.[A-Za-z0-9]{2,8}")) {
            String type = getContentResolver().getType(file);
            String extension = "audio/mpeg".equals(type) ? "mp3" : MimeTypeMap.getSingleton().getExtensionFromMimeType(type);
            if (extension != null) name += "." + extension;
        }
        return name;
    }

    // --- What the pages can ask for (web/js/phone.js)

    private final class Bridge {
        private File saved(String name) {
            if (!name.matches("[a-z0-9-]{1,80}\\.json")) throw new IllegalArgumentException("bad name");
            return new File(new File(getFilesDir(), "saved"), name);
        }

        @JavascriptInterface public String read(String name) throws IOException { return Files.read(saved(name)); }

        @JavascriptInterface
        public void write(String name, String text) throws IOException {
            if (text.isEmpty()) saved(name).delete();
            else Files.write(saved(name), text);
        }

        @JavascriptInterface public String readSong(String id) throws IOException { return songs.read(id); }

        @JavascriptInterface public void removeSong(String id) { songs.remove(id); }

        @JavascriptInterface public String pc() { return pc.name(); }

        @JavascriptInterface public void forget() { pc.forget(); }

        @JavascriptInterface
        public void call(int ticket, String method, String path, String body) {
            work.execute(() -> {
                Pc.Reply reply = pc.call(method, path, body);
                reply(ticket, reply.status, reply.text);
            });
        }

        @JavascriptInterface
        public void pair(int ticket, String hosts, int port, String code) {
            work.execute(() -> {
                try {
                    Pc.Reply reply = pc.pair(new JSONArray(hosts), port, code);
                    reply(ticket, reply.status, reply.text);
                } catch (Exception e) {
                    reply(ticket, 0, "");
                }
            });
        }

        @JavascriptInterface
        public void copySong(int ticket, String id, String song, String files, boolean replace) {
            work.execute(() -> {
                long[] last = {0};
                try {
                    int status = songs.copy(id, song, new JSONArray(files), replace, share -> {
                        long now = System.currentTimeMillis();
                        if (now - last[0] < 200) return;
                        last[0] = now;
                        run("phoneProgress(" + JSONObject.quote(id) + "," + share + ")");
                    });
                    reply(ticket, status, "");
                } catch (Pc.Away | java.net.SocketException | java.net.SocketTimeoutException e) {
                    reply(ticket, 0, "");
                } catch (Exception e) {
                    reply(ticket, 500, "{\"detail\":\"The song couldn't be saved. Check that your phone has free space.\"}");
                }
            });
        }

        @JavascriptInterface public String release() throws IOException { return updater.release(); }

        @JavascriptInterface
        public void lookForUpdate(int ticket) {
            work.execute(() -> {
                Pc.Reply reply = updater.look();
                reply(ticket, reply.status, reply.text);
            });
        }

        @JavascriptInterface
        public void installUpdate(int ticket) {
            work.execute(() -> {
                Pc.Reply reply = updater.install();
                reply(ticket, reply.status, reply.text);
            });
        }

        /** Opens Android's file list, then sends what was picked to the PC. */
        @JavascriptInterface
        public void pick(int ticket, String path, boolean many) {
            runOnUiThread(() -> {
                pickTicket = ticket;
                pickPath = path;
                Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE);
                // Sheet music has no file type that every phone knows, so it can't be asked for by type.
                intent.setType(many ? "audio/*" : "*/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE, many);
                try {
                    startActivityForResult(intent, PICK);
                } catch (ActivityNotFoundException e) {
                    pickPath = null;
                    reply(ticket, 500, "{\"detail\":\"This phone has no app for choosing files.\"}");
                }
            });
        }

        /** The link that opened the app, once. Also starts sending songs shared from other apps. */
        @JavascriptInterface
        public String started() {
            runOnUiThread(() -> {
                if (shared.isEmpty()) return;
                List<Uri> files = shared;
                shared = new ArrayList<>();
                send(files, "/api/songs", answers -> run("phoneShared(" + JSONObject.quote(answers) + ")"));
            });
            String link = started;
            started = "";
            return link;
        }

        @JavascriptInterface
        public void awake(boolean on) {
            runOnUiThread(() -> {
                if (on) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            });
        }

        /** What sound comes out of now; each pair of headphones has its own delay. */
        @JavascriptInterface
        public String output() {
            String wired = null;
            for (AudioDeviceInfo device : audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS)) {
                switch (device.getType()) {
                    case AudioDeviceInfo.TYPE_BLUETOOTH_A2DP:
                    case AudioDeviceInfo.TYPE_HEARING_AID:
                    case 26: // Bluetooth LE headphones
                        return device.getProductName().toString();
                    case AudioDeviceInfo.TYPE_WIRED_HEADPHONES:
                    case AudioDeviceInfo.TYPE_WIRED_HEADSET:
                    case AudioDeviceInfo.TYPE_USB_HEADSET:
                    case AudioDeviceInfo.TYPE_USB_DEVICE:
                        wired = "Wired headphones";
                        break;
                    default:
                        break;
                }
            }
            return wired == null ? "Phone speaker" : wired;
        }
    }
}
