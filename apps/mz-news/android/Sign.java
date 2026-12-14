import com.android.apksig.*;
import java.io.*;
import java.security.*;
import java.security.cert.X509Certificate;
import java.util.*;
class Sign {
 public static void main(String[] args)throws Exception{
    KeyStore store=KeyStore.getInstance("PKCS12");
    char[] pass="android".toCharArray();
    try(FileInputStream stream = new FileInputStream("tools/debug.p12")){store.load(stream,pass);}
    ApkSigner.SignerConfig key = new ApkSigner.SignerConfig.Builder("debug",(PrivateKey)store.getKey("debug",pass),Collections.singletonList((X509Certificate)store.getCertificate("debug"))).build();
    File out = new File("MZFood-class.apk");
    new ApkSigner.Builder(Collections.singletonList(key)).setInputApk(new File("build/unsigned.apk")).setOutputApk(out).setV1SigningEnabled(false).setV2SigningEnabled(true).setV3SigningEnabled(true).setV4SigningEnabled(false).build().sign();
    ApkVerifier.Result result=new ApkVerifier.Builder(out).build().verify();
    System.out.println("verified="+result.isVerified()+" v2="+result.isVerifiedUsingV2Scheme()+" v3="+result.isVerifiedUsingV3Scheme()+" errors="+result.getAllErrors());
    if(!result.isVerified())throw new Exception("Invalid APK");
 }
}
