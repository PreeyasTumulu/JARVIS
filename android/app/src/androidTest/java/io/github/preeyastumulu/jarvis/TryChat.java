package io.github.preeyastumulu.jarvis;

import android.app.Activity;
import android.os.Bundle;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * A chat app with nobody in it, so that sending can be tried. It runs by itself and not inside the
 * test, where Kotlin's library would be missing: that is why it is written in Java.
 */
public class TryChat extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setFitsSystemWindows(true);
        TextView sent = new TextView(this);
        sent.setText("Ravi");
        EditText field = new EditText(this);
        field.setHint("Message");
        field.setMaxLines(4); // as in real ones, or a long message pushes Send off the screen
        Button send = new Button(this);
        send.setAllCaps(false);
        send.setText("Send");
        send.setOnClickListener(view -> {
            sent.append("\nSent: " + field.getText());
            field.setText("");
        });
        page.addView(field);
        page.addView(send);
        page.addView(sent);
        setContentView(page);
    }
}
