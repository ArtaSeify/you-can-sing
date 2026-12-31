package local.youcansing;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.concurrent.ExecutorCompletionService;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.json.JSONArray;
import org.json.JSONObject;

/** The connection to the app on the PC. */
final class Pc {
    /** The PC can't be reached at any address we know. */
    static final class Away extends IOException {
        Away() { super("away"); }
    }

    static final class Reply {
        final int status;
        final String text;

        Reply(int status, String text) {
            this.status = status;
            this.text = text;
        }
    }

    interface Progress { void at(long bytes, long total); }

    private static final int CONNECT_MS = 2500;
    private static final int READ_MS = 180_000; // changing the key of a long song takes a while

    private final File file;
    private JSONObject saved; // {id, key, pc, hosts, port}, or null when not connected
    private volatile String base; // the address that worked last

    Pc(File file) {
        this.file = file;
        try {
            String text = Files.read(file);
            saved = text.isEmpty() ? null : new JSONObject(text);
        } catch (Exception e) {
            saved = null;
        }
    }

    synchronized String name() { return saved == null ? "" : saved.optString("pc"); }

    synchronized void forget() {
        saved = null;
        base = null;
        file.delete();
    }

    /** Swap the code shown on the PC for a key. Returns the PC's answer without the key. */
    Reply pair(JSONArray hosts, int port, String code) throws Exception {
        String phone = android.os.Build.MANUFACTURER + " " + android.os.Build.MODEL;
        byte[] body = new JSONObject().put("code", code).put("name", phone).toString().getBytes(StandardCharsets.UTF_8);
        String found = firstThatAnswers(hosts, port, base -> {
            Reply reply = send(open(base + "/hosts", "GET", null, 5000), null);
            return reply.status == 200 && new JSONObject(reply.text).has("hosts");
        });
        if (found == null) return new Reply(0, "");
        Reply reply = send(open(found + "/pair", "POST", null, 15_000), body);
        if (reply.status != 200) return reply;
        JSONObject answer = new JSONObject(reply.text);
        JSONObject keep = new JSONObject();
        for (String name : new String[] {"id", "key", "pc", "hosts", "port"}) keep.put(name, answer.get(name));
        // The address just used may be one the PC doesn't know about itself.
        String host = new URL(found).getHost();
        if (!answer.getJSONArray("hosts").toString().contains("\"" + host + "\"")) keep.getJSONArray("hosts").put(host);
        synchronized (this) {
            Files.write(file, keep.toString());
            saved = keep;
            base = found;
        }
        answer.remove("key");
        return new Reply(200, answer.toString());
    }

    private interface Check { boolean ok(String base) throws Exception; }

    private static String firstThatAnswers(JSONArray hosts, int port, Check check) throws Exception {
        ExecutorService pool = Executors.newCachedThreadPool();
        try {
            ExecutorCompletionService<String> race = new ExecutorCompletionService<>(pool);
            int count = hosts.length();
            for (int i = 0; i < count; i++) {
                String base = "http://" + hosts.getString(i) + ":" + port;
                race.submit(() -> check.ok(base) ? base : null);
            }
            long end = System.nanoTime() + TimeUnit.SECONDS.toNanos(8);
            for (int i = 0; i < count; i++) {
                Future<String> done = race.poll(end - System.nanoTime(), TimeUnit.NANOSECONDS);
                if (done == null) return null;
                try {
                    if (done.get() != null) return done.get();
                } catch (Exception ignored) {
                    // This address doesn't answer; another one might.
                }
            }
            return null;
        } finally {
            pool.shutdownNow();
        }
    }

    /** The PC's address, checked so our key never goes to some other computer. */
    private String base() throws Exception {
        String known = base;
        if (known != null) return known;
        JSONObject pc;
        synchronized (this) { pc = saved; }
        if (pc == null) throw new Away();
        byte[] random = new byte[16];
        new SecureRandom().nextBytes(random);
        String nonce = hex(random);
        byte[] shared = hex(MessageDigest.getInstance("SHA-256").digest(bytes(pc.getString("key")))).getBytes(StandardCharsets.UTF_8);
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(shared, "HmacSHA256"));
        String proof = hex(mac.doFinal(bytes(nonce)));
        String path = "/hello?phone=" + URLEncoder.encode(pc.getString("id"), "UTF-8") + "&nonce=" + nonce;
        String found = firstThatAnswers(pc.getJSONArray("hosts"), pc.getInt("port"), base -> {
            Reply reply = send(open(base + path, "GET", null, 5000), null);
            return reply.status == 200 && proof.equals(new JSONObject(reply.text).optString("proof"));
        });
        if (found == null) throw new Away();
        base = found;
        return found;
    }

    private synchronized String key() { return saved == null ? "" : saved.optString("key"); }

    private static HttpURLConnection open(String url, String method, String key, int readMs) throws IOException {
        HttpURLConnection connection = (HttpURLConnection) new URL(url).openConnection();
        connection.setConnectTimeout(CONNECT_MS);
        connection.setReadTimeout(readMs);
        connection.setInstanceFollowRedirects(false);
        connection.setUseCaches(false);
        if (key != null) connection.setRequestProperty("Authorization", "Bearer " + key);
        connection.setRequestMethod(method);
        return connection;
    }

    private static Reply send(HttpURLConnection connection, byte[] body) throws IOException {
        try {
            if (body != null) {
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json");
                connection.setFixedLengthStreamingMode(body.length);
                try (OutputStream out = connection.getOutputStream()) { out.write(body); }
            }
            return reply(connection);
        } finally {
            connection.disconnect();
        }
    }

    private static Reply reply(HttpURLConnection connection) throws IOException {
        int status = connection.getResponseCode();
        InputStream in = status < 400 ? connection.getInputStream() : connection.getErrorStream();
        if (in == null) return new Reply(status, "");
        try (InputStream stream = in) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            Files.copy(stream, out, null);
            return new Reply(status, new String(out.toByteArray(), StandardCharsets.UTF_8));
        }
    }

    private interface Work<T> { T on(String base) throws Exception; }

    /** Runs work against the PC. If the address stopped working, finds a new one and, if safe, tries again. */
    private <T> T reach(boolean repeat, Work<T> work) throws Exception {
        boolean checked = base == null;
        String at = base();
        try {
            return work.on(at);
        } catch (IOException e) {
            base = null;
            boolean unsent = e instanceof java.net.ConnectException || e instanceof java.net.NoRouteToHostException
                || (e instanceof java.net.SocketTimeoutException && String.valueOf(e.getMessage()).contains("connect"));
            if (checked || !(repeat || unsent)) throw e;
            return work.on(base());
        }
    }

    Reply call(String method, String path, String json) {
        try {
            byte[] body = json.isEmpty() ? null : bytes(json);
            return reach(method.equals("GET"), at -> send(open(at + path, method, key(), READ_MS), body));
        } catch (Exception e) {
            return new Reply(0, "");
        }
    }

    /** Saves an answer in a file. Returns the status; the file only appears if it is 200. */
    int download(String path, File target, Progress progress) throws Exception {
        return reach(true, at -> {
            HttpURLConnection connection = open(at + path, "GET", key(), READ_MS);
            File part = new File(target.getPath() + "." + Thread.currentThread().getId() + ".part");
            try {
                int status = connection.getResponseCode();
                if (status != 200) return status;
                long total = connection.getContentLengthLong();
                try (InputStream in = connection.getInputStream(); FileOutputStream out = new FileOutputStream(part)) {
                    Files.copy(in, out, progress == null ? null : bytes -> progress.at(bytes, total));
                }
                if (total >= 0 && part.length() != total) throw new IOException("cut short");
                if (!part.renameTo(target)) throw new IOException("can't save");
                return 200;
            } finally {
                part.delete();
                connection.disconnect();
            }
        });
    }

    interface Source { InputStream open() throws IOException; }

    /** Sends one file the way a web form does. */
    Reply upload(String path, String name, Source source) {
        try (InputStream test = source.open()) {
            test.read();
        } catch (Exception e) {
            return new Reply(400, "{\"detail\":\"That file couldn't be read. If it's kept online, download it to your phone first.\"}");
        }
        try {
            return reach(false, at -> {
                HttpURLConnection connection = open(at + path, "POST", key(), READ_MS);
                try {
                    String edge = "----" + Long.toHexString(new SecureRandom().nextLong());
                    connection.setDoOutput(true);
                    connection.setChunkedStreamingMode(1 << 16);
                    connection.setRequestProperty("Content-Type", "multipart/form-data; boundary=" + edge);
                    String safe = name.replaceAll("[\\p{Cntrl}\"\\\\]", "_");
                    try (InputStream in = source.open(); OutputStream out = connection.getOutputStream()) {
                        out.write(bytes("--" + edge + "\r\nContent-Disposition: form-data; name=\"file\"; filename=\"" + safe
                            + "\"\r\nContent-Type: application/octet-stream\r\n\r\n"));
                        Files.copy(in, out, null);
                        out.write(bytes("\r\n--" + edge + "--\r\n"));
                    }
                    return reply(connection);
                } finally {
                    connection.disconnect();
                }
            });
        } catch (Exception e) {
            return new Reply(0, "");
        }
    }

    private static byte[] bytes(String text) { return text.getBytes(StandardCharsets.UTF_8); }

    private static String hex(byte[] data) {
        StringBuilder text = new StringBuilder();
        for (byte b : data) text.append(String.format("%02x", b));
        return text.toString();
    }
}
