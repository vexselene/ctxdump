package demo;

import java.util.HashMap;
import java.util.Map;

/** A bounded cache. */
public class Cache<T> {
    private final Map<String, T> store = new HashMap<>();
    private int hits;
    public static final int LIMIT = 10;

    /** Creates a cache. */
    public Cache(int limit) {
        this.hits = 0;
        System.out.println(limit);
    }

    /** Looks up a key. */
    public T get(String key) {
        hits++;
        T value = store.get(key);
        return value;
    }

    private void evict() {
        store.clear();
        hits = 0;
    }

    public int size() { return store.size(); }

    @Override
    public String toString() {
        String s = "Cache";
        s += store.size();
        return s;
    }

    protected void touch() {
        hits++;
        hits++;
    }

    private static class Node {
        int v;
        int next() {
            v++;
            return v;
        }
    }
}

interface Store {
    String load();
    default void save(String x) {
        System.out.println(x);
        System.out.println(x);
    }
}