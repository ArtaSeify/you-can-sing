package local.youcansing;

import java.io.File;
import java.io.IOException;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.json.JSONArray;

/** The finished songs kept on the phone: one folder each, with song.json, audio, cover, and sheets. */
final class Songs {
    static final String ID = "[a-z0-9-]{1,64}";
    private static final Pattern AUDIO =
        Pattern.compile("audio/(vocals|backing)\\?shift=([+-]?\\d{1,2})&speed=(\\d(?:\\.\\d{1,2})?)");
    private static final Pattern SHEET = Pattern.compile("sheet\\?shift=([+-]?\\d{1,2})");

    interface Progress { void at(double share); }

    private final File root;
    private final Pc pc;

    Songs(File root, Pc pc) {
        this.root = root;
        this.pc = pc;
        root.mkdirs();
        File[] left = root.listFiles((dir, name) -> name.endsWith(".new"));
        if (left != null) for (File f : left) Files.delete(f); // copies that were cut off
    }

    private File folder(String id) {
        if (!id.matches(ID)) throw new IllegalArgumentException("bad song");
        return new File(root, id);
    }

    /** What a request is called on the phone, or null if it isn't one we know. */
    private static String fileName(String wanted) {
        if (wanted.equals("cover")) return "cover";
        Matcher sheet = SHEET.matcher(wanted);
        if (sheet.matches()) return "sheet_" + Integer.parseInt(sheet.group(1)) + ".svg";
        Matcher audio = AUDIO.matcher(wanted);
        if (!audio.matches()) return null;
        long speed = Math.round(Double.parseDouble(audio.group(3)) * 100);
        return audio.group(1) + "_" + Integer.parseInt(audio.group(2)) + "_" + speed + ".ogg";
    }

    private static String path(String id, String wanted) {
        return "/api/songs/" + id + "/" + wanted + (wanted.contains("?") ? "&small=true" : "");
    }

    /** A song's file, fetched from the PC the first time. Returns null if the PC has no such thing. */
    File get(String id, String wanted) throws Exception {
        String name = fileName(wanted);
        File folder = folder(id);
        if (name == null) return null;
        File file = new File(folder, name);
        synchronized (file.getPath().intern()) {
            if (file.exists()) return file;
            if (!folder.exists()) return null;
            return pc.download(path(id, wanted), file, null) == 200 ? file : null;
        }
    }

    String read(String id) throws IOException { return Files.read(new File(folder(id), "song.json")); }

    void remove(String id) { Files.delete(folder(id)); }

    /** Saves a song with its files. With replace, anything kept from before goes; otherwise only its sheets do. */
    synchronized int copy(String id, String song, JSONArray wanted, boolean replace, Progress progress) throws Exception {
        File folder = folder(id);
        File into = new File(root, id + ".new");
        Files.delete(into);
        if (!into.mkdirs()) throw new IOException("can't save");
        try {
            int count = wanted.length();
            for (int i = 0; i < count; i++) {
                String each = wanted.getString(i);
                String name = fileName(each);
                if (name == null) throw new IllegalArgumentException("bad file");
                int done = i;
                int status = pc.download(path(id, each), new File(into, name), (bytes, total) -> {
                    if (total > 0) progress.at((done + (double) bytes / total) / count);
                });
                if (status != 200) return status;
            }
            Files.write(new File(into, "song.json"), song);
            if (replace || !folder.exists()) {
                Files.delete(folder);
                if (!into.renameTo(folder)) throw new IOException("can't save");
                return 200;
            }
            File[] sheets = folder.listFiles((dir, name) -> name.startsWith("sheet_"));
            if (sheets != null) for (File f : sheets) f.delete();
            File[] fresh = into.listFiles();
            if (fresh != null)
                for (File f : fresh) if (!f.renameTo(new File(folder, f.getName()))) throw new IOException("can't save");
            return 200;
        } finally {
            Files.delete(into);
        }
    }
}
