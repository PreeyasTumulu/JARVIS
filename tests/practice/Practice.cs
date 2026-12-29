// A small app to practise in: every kind of control Jarvis meets in real apps, and it writes down
// what was really done to it (a line of JSON in the file named on the command line).
// Built by scripts/windows_tasks.py with the compiler that comes with Windows.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

class Practice : Form
{
    readonly string file;
    readonly SortedDictionary<string, string> state = new SortedDictionary<string, string>();

    void Note(string what, object value)
    {
        state[what] = Convert.ToString(value).ToLowerInvariant();
        var parts = state.Select(p => "\"" + p.Key + "\": \"" + p.Value.Replace("\"", "'").Replace("\r\n", " ") + "\"");
        File.WriteAllText(file, "{" + string.Join(", ", parts.ToArray()) + "}");
    }

    T Put<T>(Control on, T control, string text, int x, int y, int width) where T : Control
    {
        control.Text = text;
        control.SetBounds(x, y, width, control.Height);
        on.Controls.Add(control);
        return control;
    }

    void Check(Control on, string text, bool set, int y)
    {
        var box = Put(on, new CheckBox(), text, 16, y, 200);
        box.Checked = set;
        Note(text, set);
        box.CheckedChanged += delegate { Note(text, box.Checked); };
    }

    void Press(Control on, string text, string what, int x, int y)
    {
        Note(what, 0);
        int times = 0;
        Put(on, new Button(), text, x, y, 90).Click += delegate { Note(what, ++times); };
    }

    ListBox Items(Control on, string name, int x, params string[] items)
    {
        Put(on, new Label(), name, x, 12, 140);
        var list = Put(on, new ListBox(), "", x, 36, 150);
        list.Height = 150;
        list.AccessibleName = name;
        list.AllowDrop = true;
        list.Items.AddRange(items);
        list.DragEnter += (s, e) => e.Effect = DragDropEffects.Move;
        return list;
    }

    static string All(ListBox list)
    {
        return string.Join(" ", list.Items.Cast<string>().ToArray());
    }

    Practice(string file)
    {
        this.file = file;
        Text = "Practice";
        ClientSize = new Size(560, 420);
        StartPosition = FormStartPosition.CenterScreen;

        var tabs = new TabControl { Dock = DockStyle.Fill };
        var general = new TabPage("General");
        var notes = new TabPage("Notes");
        var lists = new TabPage("Lists");
        tabs.TabPages.AddRange(new[] { general, notes, lists });
        Controls.Add(tabs);
        Note("tab", "general");
        tabs.SelectedIndexChanged += delegate { Note("tab", tabs.SelectedTab.Text); };

        Check(general, "Dark mode", false, 12);
        Check(general, "Sounds", true, 38);
        Check(general, "Spell checker", false, 64);

        var sizes = Put(general, new GroupBox(), "Text size", 16, 96, 240);
        sizes.Height = 54;
        int x = 10;
        Note("size", "medium");
        foreach (var size in new[] { "Small", "Medium", "Large" })
        {
            var name = size;
            var radio = Put(sizes, new RadioButton(), name, x, 20, 72);
            radio.Checked = name == "Medium";
            radio.CheckedChanged += delegate { if (radio.Checked) Note("size", name); };
            x += 76;
        }

        Put(general, new Label(), "Language", 290, 14, 70);
        var language = Put(general, new ComboBox(), "", 364, 12, 130);
        language.DropDownStyle = ComboBoxStyle.DropDownList;
        language.AccessibleName = "Language";
        language.Items.AddRange(new object[] { "English", "French", "Hindi", "Telugu" });
        language.SelectedIndex = 0;
        Note("language", "english");
        language.SelectedIndexChanged += delegate { Note("language", language.Text); };

        int y = 164;
        foreach (var place in new[] { "Home", "Work" })
        {
            var box = Put(general, new GroupBox(), place + " address", 16, y, 360);
            box.Height = 58;
            var street = Put(box, new TextBox(), "", 12, 22, 220);
            street.AccessibleName = "Street";
            Press(box, "Save", "saved " + place.ToLowerInvariant(), 250, 20);
            y += 66;
        }

        Press(general, "Apply", "applied", 16, 304);
        Press(general, "Reset", "reset", 112, 304);
        Put(general, new Button(), "Refresh", 208, 304, 90);  // does nothing, on purpose
        Put(general, new Button(), "Upgrade", 304, 304, 90).Enabled = false;

        var text = Put(notes, new TextBox(), "", 16, 16, 480);
        text.Multiline = true;
        text.Height = 200;
        text.AccessibleName = "Notes";
        Note("notes", "");
        text.TextChanged += delegate { Note("notes", text.Text); };

        var todo = Items(lists, "To do", 16, "Milk", "Bread", "Eggs");
        var done = Items(lists, "Done", 200, "Rice");
        Note("done", "rice");
        Note("opened", "");
        Note("important", "");
        todo.MouseDoubleClick += (s, e) =>
        {
            int at = todo.IndexFromPoint(e.Location);
            if (at >= 0) Note("opened", todo.Items[at]);
        };
        var from = Point.Empty;
        todo.MouseDown += (s, e) => { from = e.Location; };
        todo.MouseMove += (s, e) =>
        {
            int at = todo.IndexFromPoint(from);
            bool far = Math.Abs(e.X - from.X) + Math.Abs(e.Y - from.Y) > 8;
            if (e.Button == MouseButtons.Left && far && at >= 0)
                todo.DoDragDrop(todo.Items[at], DragDropEffects.Move);
        };
        done.DragDrop += (s, e) =>
        {
            var item = (string)e.Data.GetData(typeof(string));
            todo.Items.Remove(item);
            done.Items.Add(item);
            Note("done", All(done));
        };
        var menu = new ContextMenuStrip();
        int under = -1;
        foreach (var entry in new[] { "Rename", "Mark important", "Archive" })
        {
            var name = entry;
            menu.Items.Add(name).Click += delegate
            {
                if (name == "Mark important" && under >= 0) Note("important", todo.Items[under]);
            };
        }
        todo.MouseUp += (s, e) =>
        {
            if (e.Button != MouseButtons.Right) return;
            under = todo.IndexFromPoint(e.Location);
            menu.Show(todo, e.Location);
        };

        var bar = new MenuStrip();
        var fileMenu = (ToolStripMenuItem)bar.Items.Add("File");
        fileMenu.DropDownItems.Add("New");
        fileMenu.DropDownItems.Add("Preferences...").Click += delegate { Preferences(); };
        var view = (ToolStripMenuItem)bar.Items.Add("View");
        var zoom = (ToolStripMenuItem)view.DropDownItems.Add("Zoom");
        Note("zoom", "100%");
        foreach (var share in new[] { "100%", "150%", "200%" })
        {
            var name = share;
            zoom.DropDownItems.Add(name).Click += delegate { Note("zoom", name); };
        }
        Controls.Add(bar);
        MainMenuStrip = bar;
        Note("name", "");
    }

    void Preferences()
    {
        using (var ask = new Form { Text = "Preferences", ClientSize = new Size(300, 110), StartPosition = FormStartPosition.CenterParent })
        {
            Put(ask, new Label(), "Your name", 12, 18, 70);
            var name = Put(ask, new TextBox(), "", 90, 16, 190);
            name.AccessibleName = "Your name";
            var ok = Put(ask, new Button(), "OK", 100, 66, 80);
            var cancel = Put(ask, new Button(), "Cancel", 200, 66, 80);
            ok.DialogResult = DialogResult.OK;
            cancel.DialogResult = DialogResult.Cancel;
            if (ask.ShowDialog(this) == DialogResult.OK) Note("name", name.Text);
        }
    }

    [STAThread]
    static void Main(string[] args)
    {
        Application.EnableVisualStyles();
        var app = new Practice(args[0]);
        if (args.Length > 1) return;  // only to see that it can be made
        Application.Run(app);
    }
}
