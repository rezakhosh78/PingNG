package com.v2ray.ang.plus;

import android.content.Context;
import android.util.Log;
import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import com.chaquo.python.Python;
import com.chaquo.python.PyObject;
import com.chaquo.python.android.AndroidPlatform;

public final class Engine {
    private static PyObject module;
    private static synchronized PyObject get(Context context) {
        if (module == null) {
            logXrayBuildInfo(context.getApplicationContext());
            if (!Python.isStarted()) Python.start(new AndroidPlatform(context.getApplicationContext()));
            module = Python.getInstance().getModule("ping_plus");
        }
        return module;
    }

    private static void logXrayBuildInfo(Context context) {
        try (InputStream input = context.getAssets().open("xray-core-build-info.txt");
             BufferedReader reader = new BufferedReader(new InputStreamReader(input))) {
            StringBuilder info = new StringBuilder();
            String line;
            while ((line = reader.readLine()) != null) {
                if (info.length() > 0) info.append(" | ");
                info.append(line);
            }
            Log.i("PingNG-Xray", "Build-verified Xray core: " + info);
        } catch (Exception missing) {
            Log.w("PingNG-Xray", "Xray core build marker missing; packaged AAR version is UNVERIFIED");
        }
    }

    public static synchronized String start(Context c,String raw,String json,String server,int port,String host) {
        return get(c).callAttr("configure",raw,json,server,port,host).toString();
    }
    public static synchronized void stop() {
        if (module != null) module.callAttr("stop");
    }
    public static synchronized String logs(Context c,String action) {
        if (module == null && !action.equals("on")) return "0";
        return get(c).callAttr("logs",action).toString();
    }
}
