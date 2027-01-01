package lab;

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
    RedisCommands<String,String> cache;
    Channel channel;
    MinioClient objects;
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
    final TreeMap<Integer,String> ring=new TreeMap<>();
    { for(int i=0;i<128;i++){ring.put(mix(2000+i),"db");ring.put(mix(3000+i),"shard");} }
    int mix(int n){return new SplittableRandom(n).nextInt();}
    String master(int group){
        if(!has("shard"))return "db";
        if(!has("hash"))return group%2==0?"db":"shard";
        var dest=ring.ceilingEntry(mix(group));
        return (dest==null?ring.firstEntry():dest).getValue();
    }
    JdbcTemplate db(){return databases.get("db");}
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
            if(j.queryForObject("select count(*) from rounds",Long.class)==0){
                j.execute("insert into rounds(g) select generate_series(1,1000)");
                String where=has("shard")?" where g in ("+java.util.stream.IntStream.rangeClosed(1,1000)
                    .filter(n->master(n).equals(host)).mapToObj(String::valueOf).collect(java.util.stream.Collectors.joining(","))+")":"";
                j.execute("insert into votes select g, -u, (u%3)+1 from generate_series(1,1000) g cross join generate_series(1,100) u"+where);
                j.execute("analyze votes");
            }
        });
    }
    @Override public void run(ApplicationArguments args) throws Exception{
        if(name.equals("menu")){ready=true;return;}
        databases.put("db",connect("db"));
        if(has("shard"))databases.put("shard",connect("shard"));
        databases.forEach(this::schema);
        if(has("replica"))databases.put("replica",connect("replica"));
        if(has("redis"))cache=RedisClient.create("redis://redis:6379").connect().sync();
        if(has("queue"))messages();
        if(!name.equals("worker"))photos();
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
        if(has("limit")&&call("redis","令牌桶",()->cache.<Long>eval(LIMIT,ScriptOutputType.INTEGER,"limit:"+uid))==0){
            count("reject");throw new ResponseStatusException(HttpStatus.TOO_MANY_REQUESTS);
        }
    }
    @GetMapping("/results") String results(@RequestParam int g,@RequestParam int uid){
        check(g,uid);limit(uid);
        boolean fresh=has("fresh")&&call("redis","写后读",()->cache.exists("fresh:"+g+":"+uid))>0;
        String key="results:"+g;
        if(has("cache")&&!fresh){
            String v=call("redis","查票数",()->cache.get(key));
            if(v!=null){count("hit");return v;}
        }
        String node=master(g).equals("db")&&has("replica")&&!fresh?"replica":master(g);
        String value=call(node,"统计票数",()->databases.get(node).queryForMap(
            "select count(*) filter(where choice=1) as a,count(*) filter(where choice=2) as b,count(*) filter(where choice=3) as c from votes where g=?",g).toString());
        if(has("cache")&&!fresh)call("redis","填充缓存",()->cache.setex(key,5,value));
        return value;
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
        if(has("cache"))call("redis","清除票数",()->cache.del("results:"+g));
        if(has("fresh"))call("redis","标记写入",()->cache.setex("fresh:"+g+":"+uid,5,"1"));
        return result;
    }
    @GetMapping("/session") Map<String,Object> session(@RequestParam int uid){
        check(1,uid);
        long visits=has("shared")?call("redis","共享会话",()->cache.incr("session:"+uid)):sessions.merge(uid,1L,Long::sum);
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
        call("db","投递站内通知",()->db().update("insert into inbox(g,uid) values(?,?)"+(has("dedup")?" on conflict do nothing":""),group,user));
    }
    @PostMapping("/close") String close(@RequestParam int g,@RequestParam int members){
        check(g,members);
        if(members>10000)throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        String host=master(g);
        if(call(host,"关票",()->databases.get(host).update("update rounds set closed=true where g=? and not closed",g))==0)return "已关票";
        if(has("queue"))call("queue","提交关票通知",()->publish(g+",0,"+members,0));
        else for(int i=1;i<=members;i++)deliver(g,i);
        return "已关票";
    }
    synchronized boolean publish(String value,int retries){
        try{
            var props=new AMQP.BasicProperties.Builder().deliveryMode(2).headers(Map.of("tries",retries)).build();
            channel.basicPublish("","notifications",props,value.getBytes(UTF_8));
            return true;
        }catch(Exception e){throw new IllegalStateException(e);}
    }
    void messages()throws Exception{
        ConnectionFactory factory=new ConnectionFactory();
        factory.setHost("queue");factory.setUsername("lab");factory.setPassword("local-lab");
        var connection=factory.newConnection();
        channel=connection.createChannel();
        channel.queueDeclare("dead",true,false,false,null);
        channel.queueDeclare("notifications",true,false,false,Map.of("x-dead-letter-exchange","","x-dead-letter-routing-key","dead"));
        if(!name.equals("worker"))return;
        Channel consumer=connection.createChannel();
        consumer.basicQos(32);
        consumer.basicConsume("notifications",false,(tag,msg)->{
            String body=new String(msg.getBody(),UTF_8);
            long seq=msg.getEnvelope().getDeliveryTag();
            count("consumed");
            try{
                var ids=Arrays.stream(body.split(",")).mapToInt(Integer::parseInt).toArray();
                if(ids[1]==0){
                    for(int i=1;i<=ids[2];i++)publish(ids[0]+","+i+",0",0);
                }else deliver(ids[0],ids[1]);
                consumer.basicAck(seq,false);
            }catch(Exception e){
                int tries=(Integer)msg.getProperties().getHeaders().get("tries");
                if(tries<3){count("retry");publish(body,tries+1);consumer.basicAck(seq,false);}
                else{count("dead");consumer.basicReject(seq,false);}
            }
        },tag->{});
    }
    void photos()throws Exception{
        if(has("store")){
            objects=MinioClient.builder().endpoint("http://store:9000").credentials("lunchlab","local-lab-photos").build();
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
        if(objects!=null)objects.putObject(PutObjectArgs.builder().bucket("lunch").object("menu.jpg")
            .stream(new ByteArrayInputStream(data),data.length,-1).contentType("image/jpeg").build());
        else db().update("insert into images values(1,?) on conflict(id) do update set data=excluded.data",data);
    }
    @PostMapping("/photo") String upload(@RequestBody byte[] data)throws Exception{
        if(data.length>6_000_000)throw new ResponseStatusException(HttpStatus.PAYLOAD_TOO_LARGE);
        var img=ImageIO.read(new ByteArrayInputStream(data));
        if(img==null)throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        savePhoto(img);return "已上传";
    }
    @GetMapping(value="/photo",produces="image/jpeg") byte[] photo(){
        if(objects==null)return call("db","读取照片",()->db().queryForObject("select data from images where id=1",byte[].class));
        return call("store","下载照片",()->{
            try(var obj=objects.getObject(GetObjectArgs.builder().bucket("lunch").object("menu.jpg").build())){
                return obj.readAllBytes();
            }catch(Exception e){throw new IllegalStateException(e);}
        });
    }
    @GetMapping("/restaurants") String restaurants(){return "面馆 4.7 · 火锅 4.5 · 轻食 4.6";}
    String fetch(){
        return call("menu","获取餐厅",()->{
            try{
                var req=HttpRequest.newBuilder(URI.create("http://menu:8080/restaurants"))
                    .timeout(Duration.ofSeconds(has("breaker")?1:4)).build();
                var res=client.send(req,HttpResponse.BodyHandlers.ofString());
                if(res.statusCode()!=200)throw new IOException();
                return res.body();
            }catch(Exception e){throw new IllegalStateException(e);}
        });
    }
    String fallback(){count("fallback");return "面馆 · 火锅 · 轻食（评分暂不可用）";}
    @GetMapping("/menu") String menu()throws InterruptedException{
        if(!has("menu"))return restaurants();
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
