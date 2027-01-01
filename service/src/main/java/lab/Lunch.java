package lab;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.rabbitmq.client.*;
import com.zaxxer.hikari.*;
import io.lettuce.core.*;
import io.lettuce.core.api.sync.RedisCommands;
import io.minio.*;
import io.opentelemetry.api.common.*;
import io.opentelemetry.api.trace.*;
import io.opentelemetry.exporter.otlp.http.trace.OtlpHttpSpanExporter;
import io.opentelemetry.sdk.resources.Resource;
import io.opentelemetry.sdk.trace.*;
import io.opentelemetry.sdk.trace.export.BatchSpanProcessor;
import io.opentelemetry.sdk.trace.samplers.Sampler;
import jakarta.servlet.http.*;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.autoconfigure.*;
import org.springframework.boot.autoconfigure.jdbc.DataSourceAutoConfiguration;
import org.springframework.http.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.HandlerInterceptor;
import org.springframework.web.servlet.config.annotation.*;
import java.awt.*;
import java.awt.image.BufferedImage;
import javax.imageio.ImageIO;
import java.io.*;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.*;
import java.util.List;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import java.util.function.Supplier;
import static java.nio.charset.StandardCharsets.UTF_8;

@SpringBootApplication(exclude=DataSourceAutoConfiguration.class)
@RestController
public class Lunch implements WebMvcConfigurer, ApplicationRunner {
    public static void main(String[] args) { SpringApplication.run(Lunch.class,args); }
    final String name = System.getenv().getOrDefault("NODE","api");
    final Set<String> features = new HashSet<>(Arrays.asList(System.getenv().getOrDefault("FEATURES","").split(",")));
    boolean has(String feature){return features.contains(feature);}
    final Map<String,JdbcTemplate> databases = new LinkedHashMap<>();
    final Map<String,AtomicLong> counters = new ConcurrentHashMap<>();
    final AtomicInteger running = new AtomicInteger(), failures = new AtomicInteger();
    final AtomicLong openUntil = new AtomicLong();
    final AtomicBoolean probing = new AtomicBoolean();
    final Map<Integer,Long> sessions = new ConcurrentHashMap<>();
    final HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
    record Routes(List<String> primaries, Map<String,String> replicas, Map<String,List<String>> redis,
                  List<String> stores, List<String> menus, List<String> queues, Map<String,List<Integer>> groups) {}
    final String role=System.getenv().getOrDefault("ROLE","api");
    final Map<String,RedisCommands<String,String>> caches=new HashMap<>();
    final Map<String,Channel> channels=new LinkedHashMap<>();
    final Map<String,MinioClient> stores=new LinkedHashMap<>();
    final Map<Integer,String> overrides=new HashMap<>();
    final Map<String,List<String>> readers=new HashMap<>();
    final Map<String,AtomicInteger> rotations=new ConcurrentHashMap<>();
    Routes routes;

    String rotate(String key,List<String> pool){
        return pool.get(Math.floorMod(rotations.computeIfAbsent(key,k->new AtomicInteger()).getAndIncrement(),pool.size()));
    }
    <T> T redis(String use,String key,String operation,java.util.function.Function<RedisCommands<String,String>,T> action){
        List<String> pool=routes.redis().get(use);
        String host=pool.get(Math.floorMod(key.hashCode(),pool.size()));
        return call(host,operation,()->action.apply(caches.get(host)));
    }
    volatile boolean ready;
    final SdkTracerProvider provider = SdkTracerProvider.builder()
        .setResource(Resource.create(Attributes.of(AttributeKey.stringKey("service.name"),name)))
        .setSampler(Sampler.traceIdRatioBased(0.05))
        .addSpanProcessor(BatchSpanProcessor.builder(OtlpHttpSpanExporter.builder()
            .setEndpoint("http://jaeger:4318/v1/traces").build()).setScheduleDelay(Duration.ofMillis(300)).build()).build();
    final Tracer tracer = provider.get("lunch");

    void count(String key){ counters.computeIfAbsent(key,k->new AtomicLong()).incrementAndGet(); }

    @Override public void addInterceptors(InterceptorRegistry registry){
        registry.addInterceptor(new HandlerInterceptor(){
            public boolean preHandle(HttpServletRequest req,HttpServletResponse res,Object handler){
                running.incrementAndGet(); count("request");
                String proxy=req.getHeader("X-Lab-Proxy");
                if(proxy!=null && proxy.matches("lb[0-9]*"))count("from_"+proxy);
                Span span=tracer.spanBuilder(req.getRequestURI()).startSpan();
                req.setAttribute("span",span);
                req.setAttribute("scope",span.makeCurrent());
                res.setHeader("X-Instance",name);
                return true;
            }
            public void afterCompletion(HttpServletRequest req,HttpServletResponse res,Object h,Exception ex){
                Span span=(Span)req.getAttribute("span");
                span.setAttribute("http.status_code",res.getStatus());
                if(res.getStatus()>=400) span.setStatus(StatusCode.ERROR);
                ((io.opentelemetry.context.Scope)req.getAttribute("scope")).close();
                span.end();running.decrementAndGet();
            }
        }).excludePathPatterns("/ready","/metrics","/error","/audit");
    }

    <T> T call(String node,String operation,Supplier<T> work){
        count(node);
        Span s=tracer.spanBuilder(node+" · "+operation).startSpan();
        try(var scope=s.makeCurrent()){return work.get();}
        catch(RuntimeException e){s.setStatus(StatusCode.ERROR);throw e;}
        finally{s.end();}
    }
    @GetMapping(value="/metrics",produces="text/plain;version=0.0.4") String metrics(){
        var b=new StringBuilder("lab_inflight "+running.get()+"\n");
        counters.forEach((k,v)->b.append("lab_calls_total{target=\"").append(k).append("\"} ").append(v.get()).append('\n'));
        return b.toString();
    }
    @GetMapping("/ready") ResponseEntity<String> health(){return ResponseEntity.status(ready?200:503).body(name);}
    JdbcTemplate connect(String host){
        HikariConfig c=new HikariConfig();
        c.setJdbcUrl("jdbc:postgresql://"+host+"/lunch?socketTimeout=6&connectTimeout=3");
        c.setUsername("lab");c.setPassword("local-lab");c.setMinimumIdle(1);
        c.setMaximumPoolSize(10);c.setConnectionTimeout(4000);
        return new JdbcTemplate(new HikariDataSource(c));
    }
    ShardRouter router;
    String master(int group){
        if(overrides.containsKey(group))return overrides.get(group);
        return routes.primaries().get(router.index(group));
    }
    String primary(){return routes.primaries().getFirst();}
    JdbcTemplate db(){return databases.get(primary());}
    void schema(String host,JdbcTemplate j){
        new TransactionTemplate(new DataSourceTransactionManager(j.getDataSource())).executeWithoutResult(tx->{
            j.execute("select pg_advisory_xact_lock(8787)");
            j.execute("create table if not exists rounds(g int primary key, closed boolean default false)");
            j.execute("create table if not exists votes(g int, uid int, choice int)");
            j.execute("create table if not exists receipts(g int,uid int,token text,choice int,primary key(g,uid,token))");
            j.execute("create table if not exists inbox(g int,uid int,delivered timestamptz default now())");
            j.execute("create table if not exists images(id int primary key,data bytea)");
            if(has("dedup")){
                j.execute("create unique index if not exists one_vote on votes(uid,g)");
                j.execute("create unique index if not exists one_notice on inbox(g,uid)");
            }
            if(has("index"))j.execute("create index if not exists votes_group on votes(g)");
            if(!has("migrated")&&j.queryForObject("select count(*) from rounds",Long.class)==0){
                j.execute("insert into rounds(g) select generate_series(1,1000)");
                String where=routes.primaries().size()>1?" where g in ("+java.util.stream.IntStream.rangeClosed(1,1000)
                    .filter(n->master(n).equals(host)).mapToObj(String::valueOf).collect(java.util.stream.Collectors.joining(","))+")":"";
                if(!where.endsWith("()"))j.execute("insert into votes select g, -u, (u%3)+1 from generate_series(1,1000) g cross join generate_series(1,100) u"+where);
                j.execute("analyze votes");
            }
        });
    }
    @Override public void run(ApplicationArguments args) throws Exception{
        if(role.equals("menu")){ready=true;return;}
        routes=new ObjectMapper().readValue(System.getenv("ROUTES"),Routes.class);
        routes.groups().forEach((host,groups)->groups.forEach(g->overrides.put(g,host)));
        int copies=has("hash")?Integer.parseInt(System.getenv().getOrDefault("VIRTUAL_NODES","128")):0;
        router=new ShardRouter(routes.primaries().size(),copies);
        for(String host:routes.primaries()){
            databases.put(host,connect(host));
        }
        // Only producers initialise shards. A worker uses the inbox database.
        if(role.equals("api"))databases.forEach(this::schema);
        routes.replicas().forEach((host,parent)->{
            databases.put(host,connect(host));
            readers.computeIfAbsent(parent,k->new ArrayList<>()).add(host);
        });
        for(var pool:routes.redis().values())for(String host:pool)
            caches.computeIfAbsent(host,h->RedisClient.create("redis://"+h+":6379").connect().sync());
        for(String host:routes.queues())messages(host);
        if(role.equals("api"))photos();
        ready=true;
    }
    void check(int g,int uid){
        if(g<1||g>1000||uid<1||uid>1000000)throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
    }
    static final String LIMIT="""
        local t=redis.call('TIME')
        local now=t[1]*1000+math.floor(t[2]/1000)
        local s=redis.call('HMGET',KEYS[1],'tokens','stamp')
        local n=math.min(10,tonumber(s[1] or 10)+(now-tonumber(s[2] or now))/1000)
        if n<1 then return 0 end
        redis.call('HSET',KEYS[1],'tokens',n-1,'stamp',now)
        redis.call('EXPIRE',KEYS[1],11)
        return 1
        """;
    void limit(int uid){
        if(has("limit")&&redis("limit","limit:"+uid,"令牌桶",cache->cache.<Long>eval(LIMIT,ScriptOutputType.INTEGER,"limit:"+uid))==0){
            count("reject");throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS);
        }
    }
    String tally(String node,int g){
        return call(node,"统计票数",()->databases.get(node).queryForMap(
            "select count(*) filter(where choice=1) as a,count(*) filter(where choice=2) as b,count(*) filter(where choice=3) as c from votes where g=?",g).toString());
    }
    @GetMapping("/results") String results(@RequestParam int g,@RequestParam int uid){
        check(g,uid);limit(uid);
        boolean fresh=has("fresh")&&redis("fresh","fresh:"+g+":"+uid,"写后读",cache->cache.exists("fresh:"+g+":"+uid))>0;
        String key="results:"+g;
        if(has("cache")&&!fresh){
            String v=redis("cache",key,"查票数",cache->cache.get(key));
            if(v!=null){count("hit");return v;}
        }
        String writer=master(g);
        String node=!fresh&&readers.containsKey(writer)?rotate(writer,readers.get(writer)):writer;
        String value=readTally(node,writer,g);
        if(has("cache")&&!fresh)redis("cache",key,"填充缓存",cache->cache.setex(key,5,value));
        return value;
    }

    String readTally(String node,String writer,int g){
        try {
            return tally(node,g);
        } catch (org.springframework.dao.DataAccessException failure) {
            if(node.equals(writer))throw failure;
            count("read_fallback");
            return tally(writer,g);
        }
    }
    @PostMapping("/vote") int vote(@RequestParam int g,@RequestParam int uid,@RequestParam int choice,@RequestParam String token){
        check(g,uid);limit(uid);
        if(choice<1||choice>3||token.length()>80||token.isBlank())throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        String host=master(g);
        var j=databases.get(host);
        int result=call(host,"投票事务",()->new TransactionTemplate(new DataSourceTransactionManager(j.getDataSource())).execute(tx->{
            boolean closed=j.queryForObject("select closed from rounds where g=? for share",Boolean.class,g);
            if(has("dedup")){
                var old=j.queryForList("select choice from receipts where g=? and uid=? and token=?",Integer.class,g,uid,token);
                if(!old.isEmpty()){count("replay");return old.getFirst();}
            }
            if(closed)throw new ResponseStatusException(HttpStatus.CONFLICT);
            if(has("dedup")){
                int inserted=j.update("insert into receipts values(?,?,?,?) on conflict do nothing",g,uid,token,choice);
                if(inserted==0)return j.queryForObject("select choice from receipts where g=? and uid=? and token=?",Integer.class,g,uid,token);
            }
            j.update("insert into votes values(?,?,?)"+(has("dedup")?" on conflict(uid,g) do update set choice=excluded.choice":""),g,uid,choice);
            return choice;
        }));
        if(has("cache"))redis("cache","results:"+g,"清除票数",cache->cache.del("results:"+g));
        if(has("fresh"))redis("fresh","fresh:"+g+":"+uid,"标记写入",cache->cache.setex("fresh:"+g+":"+uid,5,"1"));
        return result;
    }
    @GetMapping("/session") Map<String,Object> session(@RequestParam int uid){
        check(1,uid);
        long visits=has("shared")?redis("shared","session:"+uid,"共享会话",cache->cache.incr("session:"+uid)):sessions.merge(uid,1L,Long::sum);
        return Map.of("instance",name,"visits",visits);
    }

    @GetMapping("/audit") Map<String,Object> audit(@RequestParam int g,@RequestParam int uid){
        check(g,uid);
        var j=databases.get(master(g));
        var result=new LinkedHashMap<String,Object>(j.queryForMap("select count(*) as votes,count(*)-count(distinct uid) as duplicates,count(*) filter(where uid=?) as mine from votes where g=?",uid,g));
        result.putAll(db().queryForMap("select count(*) as delivered,count(*) filter(where uid=?) as notices,max(delivered) filter(where uid=?) as last_notice from inbox where g=?",uid,uid,g));
        result.put("closed",j.queryForObject("select closed from rounds where g=?",Boolean.class,g));
        result.put("primary",master(g));
        return result;
    }

    void deliver(int group,int user){
        call(primary(),"投递站内通知",()->db().update("insert into inbox(g,uid) values(?,?)"+(has("dedup")?" on conflict do nothing":""),group,user));
    }
    @PostMapping("/close") String close(@RequestParam int g,@RequestParam int members){
        check(g,members);
        if(members>10000)throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        String host=master(g);
        if(call(host,"关票",()->databases.get(host).update("update rounds set closed=true where g=? and not closed",g))==0)return "已关票";
        if(!channels.isEmpty()){
            String broker=routes.queues().get(g%routes.queues().size());
            call(broker,"提交关票通知",()->publish(broker,g+",0,"+members,0));
        }
        else for(int i=1;i<=members;i++)deliver(g,i);
        return "已关票";
    }
    synchronized boolean publish(String host,String value,int retries){
        try{
            var props=new AMQP.BasicProperties.Builder().deliveryMode(2).headers(Map.of("tries",retries)).build();
            channels.get(host).basicPublish("","notifications",props,value.getBytes(UTF_8));
            return true;
        }catch(Exception e){throw new IllegalStateException(e);}
    }
    void messages(String host)throws Exception{
        ConnectionFactory factory=new ConnectionFactory();
        factory.setHost(host);factory.setUsername("lab");factory.setPassword("local-lab");
        var connection=factory.newConnection();
        Channel channel=connection.createChannel();
        channels.put(host,channel);
        channel.queueDeclare("dead",true,false,false,null);
        channel.queueDeclare("notifications",true,false,false,Map.of("x-dead-letter-exchange","","x-dead-letter-routing-key","dead"));
        if(!role.equals("worker"))return;
        Channel consumer=connection.createChannel();
        consumer.basicQos(32);
        consumer.basicConsume("notifications",false,(tag,msg)->{
            String body=new String(msg.getBody(),UTF_8);
            long seq=msg.getEnvelope().getDeliveryTag();
            count("consumed");count("from_"+host);
            try{
                var ids=Arrays.stream(body.split(",")).mapToInt(Integer::parseInt).toArray();
                if(ids[1]==0){
                    for(int i=1;i<=ids[2];i++)publish(host,ids[0]+","+i+",0",0);
                }else deliver(ids[0],ids[1]);
                consumer.basicAck(seq,false);
            }catch(Exception e){
                int tries=(Integer)msg.getProperties().getHeaders().get("tries");
                if(tries<3){count("retry");publish(host,body,tries+1);consumer.basicAck(seq,false);}
                else{count("dead");consumer.basicReject(seq,false);}
            }
        },tag->{});
    }
    void photos()throws Exception{
        for(String host:routes.stores()){
            MinioClient objects=MinioClient.builder().endpoint("http://"+host+":9000").credentials("lunchlab","local-lab-photos").build();
            stores.put(host,objects);
            if(!objects.bucketExists(BucketExistsArgs.builder().bucket("lunch").build())){
                try{objects.makeBucket(MakeBucketArgs.builder().bucket("lunch").build());}
                catch(io.minio.errors.ErrorResponseException e){if(!objects.bucketExists(BucketExistsArgs.builder().bucket("lunch").build()))throw e;}
            }
        }
        BufferedImage img=new BufferedImage(1600,1000,BufferedImage.TYPE_INT_RGB);
        Graphics2D pen=img.createGraphics();
        pen.setPaint(new GradientPaint(0,0,new Color(0x17499a),1600,1000,new Color(0x1ab8a8)));
        pen.fillRect(0,0,1600,1000);pen.setColor(Color.WHITE);
        pen.setFont(new Font("SansSerif",Font.BOLD,140));pen.drawString("Lunch Roulette",160,520);pen.dispose();
        savePhoto(img);
    }
    synchronized void savePhoto(BufferedImage img)throws Exception{
        if(has("thumb")){
            var small=new BufferedImage(320,200,BufferedImage.TYPE_INT_RGB);
            Graphics2D g=small.createGraphics();g.drawImage(img,0,0,320,200,null);g.dispose();img=small;
        }
        var buf=new ByteArrayOutputStream();ImageIO.write(img,"jpg",buf);byte[] data=buf.toByteArray();
        for(var objects:stores.values())objects.putObject(PutObjectArgs.builder().bucket("lunch").object("menu.jpg")
            .stream(new ByteArrayInputStream(data),data.length,-1).contentType("image/jpeg").build());
        if(stores.isEmpty())db().update("insert into images values(1,?) on conflict(id) do update set data=excluded.data",data);
    }
    @PostMapping("/photo") String upload(@RequestBody byte[] data)throws Exception{
        if(data.length>6_000_000)throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE);
        var img=ImageIO.read(new ByteArrayInputStream(data));
        if(img==null)throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        savePhoto(img);return "已上传";
    }
    @GetMapping(value="/photo",produces="image/jpeg") byte[] photo(){
        if(stores.isEmpty())return call(primary(),"读取照片",()->db().queryForObject("select data from images where id=1",byte[].class));
        String host=rotate("store",routes.stores());
        return call(host,"下载照片",()->{
            var objects=stores.get(host);
            try(var obj=objects.getObject(GetObjectArgs.builder().bucket("lunch").object("menu.jpg").build())){
                return obj.readAllBytes();
            }catch(Exception e){throw new IllegalStateException(e);}
        });
    }
    @GetMapping("/restaurants") String restaurants(){return "面馆 4.7 · 火锅 4.5 · 轻食 4.6";}
    String fetch(){
        String host=rotate("menu",routes.menus());
        return call(host,"获取餐厅",()->{
            try{
                var req=HttpRequest.newBuilder(URI.create("http://"+host+":8080/restaurants"))
                    .timeout(Duration.ofSeconds(has("breaker")?1:4)).build();
                var res=client.send(req,HttpResponse.BodyHandlers.ofString());
                if(res.statusCode()!=200)throw new IOException();
                return res.body();
            }catch(Exception e){throw new IllegalStateException(e);}
        });
    }
    String fallback(){count("fallback");return "面馆 · 火锅 · 轻食（评分暂不可用）";}
    @GetMapping("/menu") String menu()throws InterruptedException{
        if(routes.menus().isEmpty())return restaurants();
        if(!has("breaker"))return fetch();
        long deadline=openUntil.get();
        boolean probe=deadline>0;
        if(probe&&(deadline>System.currentTimeMillis()||!probing.compareAndSet(false,true)))return fallback();
        try{
            for(int i=0;i<4;i++){
                try{
                    String value=fetch();failures.set(0);openUntil.set(0);return value;
                }catch(Exception e){
                    if(probe||failures.incrementAndGet()>=5){openUntil.set(System.currentTimeMillis()+30000);break;}
                    if(i<3){count("retry");Thread.sleep((1000L<<i)+ThreadLocalRandom.current().nextInt(250));}
                }
            }
            return fallback();
        }finally{if(probe)probing.set(false);}
    }
}
