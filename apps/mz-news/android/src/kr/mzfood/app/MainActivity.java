package kr.mzfood.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.*;
import android.widget.FrameLayout;
import android.widget.Toast;
import java.io.*;
import java.net.URL;
import java.util.Collections;
import javax.net.ssl.HttpsURLConnection;

public final class MainActivity extends Activity {
    static final String BUNDLED="https://appassets.androidplatform.net/";
    static final String USB="http://127.0.0.1:8118/";
    static final String DATA="https://34-64-236-178.sslip.io";
    WebView web;
    volatile boolean usb;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        FrameLayout root=new FrameLayout(this);
        root.setFitsSystemWindows(true);
        web=new WebView(this);
        root.addView(web);
        setContentView(root);
        WebSettings prefs=web.getSettings();
        prefs.setJavaScriptEnabled(true);
        prefs.setDomStorageEnabled(true);
        prefs.setGeolocationEnabled(false);
        prefs.setAllowFileAccess(false);
        prefs.setAllowContentAccess(false);
        prefs.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        prefs.setUserAgentString(prefs.getUserAgentString()+" MZFood/1.0");
        CookieManager.getInstance().setAcceptThirdPartyCookies(web,false);
        web.setWebViewClient(new Client());
        web.loadUrl(BUNDLED);
    }

    void openUsb() {
        usb=true;
        web.loadUrl(USB+"#account");
    }

    @Override public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override protected void onDestroy() {
        web.destroy();
        super.onDestroy();
    }

    static WebResourceResponse error() {
        return new WebResourceResponse("application/json","utf-8",503,"Unavailable",
          Collections.singletonMap("Cache-Control","no-store"),
          new ByteArrayInputStream("{\"error\":{\"message\":\"서버 연결을 확인해 주세요.\"}}".getBytes(java.nio.charset.StandardCharsets.UTF_8)));
    }

    // No cookies or account data forwarded to the read-only public catalogue.
    static WebResourceResponse data(Uri uri) throws IOException {
        String path=uri.getEncodedPath();
        if (!path.matches("/api/v1/(foods(/[a-zA-Z0-9_-]+(/(timeline|public-supply))?)?|trends/(rankings|lists)|public-data/products/[0-9]+)")) return error();
        String query=uri.getEncodedQuery();
        if(query!=null && query.length()>512) return error();
        HttpsURLConnection c=(HttpsURLConnection)new URL(DATA+path+(query==null?"":"?"+query)).openConnection();
        try {
            c.setConnectTimeout(8000);
            c.setReadTimeout(8000);
            c.setInstanceFollowRedirects(false);
            c.setRequestProperty("Accept","application/json");
            if(c.getResponseCode()!=200) return error();
            try(InputStream in=c.getInputStream(); ByteArrayOutputStream out=new ByteArrayOutputStream()){
                byte[] buf=new byte[8192];
                for(int n; (n=in.read(buf))!=-1; ) {
                    if(out.size()+n>4194304) return error();
                    out.write(buf,0,n);
                }
                return new WebResourceResponse("application/json","utf-8",new ByteArrayInputStream(out.toByteArray()));
            }
        } finally { c.disconnect(); }
    }

    class Client extends WebViewClient {
        @Override public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest req) {
            Uri uri=req.getUrl();
            if (!req.isForMainFrame()) return true;
            String url=uri.toString();
            if (url.startsWith(BUNDLED)) return false;
            if (url.startsWith(USB) && usb) return false;
            if ("mzfood://connect".equals(url) && req.hasGesture()) {
                new AlertDialog.Builder(MainActivity.this)
                  .setTitle("수업용 서버에 연결")
                  .setMessage("Mac에서 MZ제조기 서버를 실행하고 USB 연결을 설정한 경우에만 계속해 주세요. 실습용 이메일과 비밀번호를 사용하세요.")
                  .setNegativeButton("취소",null)
                  .setPositiveButton("연결",(d,i)->openUsb()).show();
            } else if ("https".equals(uri.getScheme()) && req.hasGesture()) {
                try {startActivity(new Intent(Intent.ACTION_VIEW,uri).addCategory(Intent.CATEGORY_BROWSABLE));}
                catch(ActivityNotFoundException e){Toast.makeText(MainActivity.this,"링크를 열 앱이 없어요.",Toast.LENGTH_SHORT).show();}
            }
            return true;
        }

        @Override public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest req) {
            Uri uri=req.getUrl();
            String url=uri.toString();
            if(!url.startsWith(BUNDLED)) {
                if(url.startsWith(USB)) return usb?null:error();
                String host=uri.getHost();
                if("https".equals(uri.getScheme()) && ("unpkg.com".equals(host)||"tile.openstreetmap.org".equals(host))) return null;
                return error();
            }
            if(!"GET".equals(req.getMethod())) return error();
            String path=uri.getEncodedPath();
            if(path.equals("/"))path="/index.html";
            try {
                if(path.startsWith("/api/v1/"))return data(uri);
                if(!path.matches("/(assets/)?[a-zA-Z0-9_-]+\\.[a-zA-Z0-9]+"))return error();
                String ext=path.substring(path.lastIndexOf('.')+1);
                String type=MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext);
                if(ext.equals("js"))type="application/javascript";
                if(ext.equals("woff2"))type="font/woff2";
                if(ext.equals("webmanifest"))type="application/manifest+json";
                if(type==null)return error();
                return new WebResourceResponse(type,null,getAssets().open(path.substring(1)));
            } catch (IOException e) {return error();}
        }

        @Override public void onReceivedError(WebView v,WebResourceRequest req,WebResourceError err) {
            if(!req.isForMainFrame() || !req.getUrl().toString().startsWith(USB))return;
            usb=false;
            v.loadUrl(BUNDLED+"#account");
            v.clearHistory();
            Toast.makeText(MainActivity.this,"Mac 서버에 연결할 수 없어요. USB 연결과 8118 포트를 확인해 주세요.",Toast.LENGTH_LONG).show();
        }
    }
}
