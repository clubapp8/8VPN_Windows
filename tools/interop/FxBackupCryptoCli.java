import java.nio.file.*; import java.security.SecureRandom; import java.util.Arrays;
import javax.crypto.*; import javax.crypto.spec.*;
public class FxBackupCryptoCli {
  static final byte[] MAGIC = "8VPNBK1".getBytes(java.nio.charset.StandardCharsets.US_ASCII);
  static SecretKeySpec key(String pw, byte[] salt) throws Exception {
    PBEKeySpec s = new PBEKeySpec(pw.toCharArray(), salt, 200000, 256);
    return new SecretKeySpec(SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(s).getEncoded(), "AES");
  }
  public static void main(String[] a) throws Exception {
    byte[] in = Files.readAllBytes(Path.of(a[2]));
    String pw = new String(Files.readAllBytes(Path.of(a[1])), "UTF-8");
    if (a[0].equals("enc")) {
      SecureRandom r = new SecureRandom(); byte[] salt = new byte[16], iv = new byte[12]; r.nextBytes(salt); r.nextBytes(iv);
      Cipher c = Cipher.getInstance("AES/GCM/NoPadding"); c.init(Cipher.ENCRYPT_MODE, key(pw, salt), new GCMParameterSpec(128, iv)); c.updateAAD(MAGIC);
      byte[] ct = c.doFinal(in); byte[] out = new byte[7+16+12+ct.length];
      System.arraycopy(MAGIC,0,out,0,7); System.arraycopy(salt,0,out,7,16); System.arraycopy(iv,0,out,23,12); System.arraycopy(ct,0,out,35,ct.length);
      Files.write(Path.of(a[3]), out);
    } else {
      byte[] salt = Arrays.copyOfRange(in,7,23), iv = Arrays.copyOfRange(in,23,35), body = Arrays.copyOfRange(in,35,in.length);
      Cipher c = Cipher.getInstance("AES/GCM/NoPadding"); c.init(Cipher.DECRYPT_MODE, key(pw, salt), new GCMParameterSpec(128, iv)); c.updateAAD(MAGIC);
      Files.write(Path.of(a[3]), c.doFinal(body));
    }
  }
}
