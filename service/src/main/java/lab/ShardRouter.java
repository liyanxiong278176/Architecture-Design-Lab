package lab;

import java.util.SplittableRandom;
import java.util.TreeMap;
import java.util.StringJoiner;

/** Shard indexes follow the ordered list of primaries. Append new shards at the end. */
public final class ShardRouter {
    private final int size;
    private final TreeMap<Integer, Integer> ring = new TreeMap<>();

    ShardRouter(int size, int copies) {
        this.size = size;
        for (int i = 0; i < size; i++)
            for (int j = 0; j < copies; j++)
                ring.put(mix(2000 + i * 1000 + j), i);
    }

    private static int mix(int seed) {
        return new SplittableRandom(seed).nextInt();
    }

    int index(int group) {
        if (ring.isEmpty()) return group % size;
        var entry = ring.ceilingEntry(mix(group));
        return (entry == null ? ring.firstEntry() : entry).getValue();
    }

    // The offline migration planner uses exactly the service's routing code.
    public static void main(String[] args) {
        var router = new ShardRouter(Integer.parseInt(args[0]), Integer.parseInt(args[1]));
        var out = new StringJoiner(",", "[", "]");
        for (int g = 1; g <= Integer.parseInt(args[2]); g++)
            out.add(Integer.toString(1 + router.index(g)));
        System.out.println(out);
    }
}
