using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using AutomationCondition = System.Windows.Automation.Condition;

internal static class NativeDesktop
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length == 1 && (args[0] == "fixture" || args[0] == "transport-fixture"))
        {
            ShowFixture(args[0] == "transport-fixture");
            return 0;
        }
        var encoding = new UTF8Encoding(false);
        Console.InputEncoding = encoding;
        Console.OutputEncoding = encoding;
        var json = new JavaScriptSerializer();
        string operation = null;
        bool dispatchStarted = false;
        try
        {
            var request = json.Deserialize<Dictionary<string, object>>(Console.In.ReadToEnd());
            operation = (string)request["operation"];
            object result = Request(
                (int)request["process"], operation,
                (string)request["name"], (string)request["value"], (int)request["limit"],
                (Dictionary<string, object>)request["guards"], ref dispatchStarted);
            Console.WriteLine(json.Serialize(new { ok = true, result = result }));
            return 0;
        }
        catch (Exception exc)
        {
            Console.WriteLine(json.Serialize(new { ok = false, error = exc.Message,
                not_invoked = operation == "invoke" && !dispatchStarted }));
            return 1;
        }
    }

    private static bool Matches(AutomationElement.AutomationElementInformation current, string selector)
    {
        if (selector.StartsWith("class:", StringComparison.Ordinal))
            return current.ClassName == selector.Substring(6);
        if (selector.StartsWith("id:", StringComparison.Ordinal))
            return current.AutomationId == selector.Substring(3);
        if (selector.StartsWith("name:", StringComparison.Ordinal)) selector = selector.Substring(5);
        return current.Name == selector;
    }

    private static string Read(AutomationElement element)
    {
        object pattern;
        string value;
        if (element.TryGetCurrentPattern(ValuePattern.Pattern, out pattern))
            value = ((ValuePattern)pattern).Current.Value;
        else if (element.TryGetCurrentPattern(TextPattern.Pattern, out pattern))
            value = ((TextPattern)pattern).DocumentRange.GetText(8193);
        else
            value = element.Current.Name ?? "";
        if (value.Length > 8192) throw new InvalidOperationException("The accessible value exceeds the read limit.");
        return value;
    }

    private static bool Supports(AutomationElement element, AutomationPattern pattern)
    {
        object value;
        return element.TryGetCurrentPattern(pattern, out value);
    }

    private static List<AutomationElement> FindExact(AutomationElementCollection roots,
                                                     AutomationCondition process, string selector,
                                                     AutomationPattern required)
    {
        var byId = selector.StartsWith("id:", StringComparison.Ordinal);
        var byClass = selector.StartsWith("class:", StringComparison.Ordinal);
        var key = byId ? AutomationElement.AutomationIdProperty
                        : byClass ? AutomationElement.ClassNameProperty : AutomationElement.NameProperty;
        var value = byId ? selector.Substring(3) : byClass ? selector.Substring(6)
                         : selector.StartsWith("name:", StringComparison.Ordinal) ? selector.Substring(5) : selector;
        var filter = new AndCondition(process, new PropertyCondition(key, value));
        var matches = new List<AutomationElement>();
        foreach (AutomationElement root in roots)
        {
            if (Matches(root.Current, selector) && (required == null || Supports(root, required)))
                matches.Add(root);
            foreach (AutomationElement item in root.FindAll(TreeScope.Descendants, filter))
                if (required == null || Supports(item, required)) matches.Add(item);
        }
        return matches;
    }

    private static object Operate(AutomationElementCollection roots, AutomationCondition process, int pid,
                                  string operation, string name, string value,
                                  Dictionary<string, object> guards, ref bool dispatchStarted)
    {
        AutomationPattern required = null;
        if (operation == "invoke") required = InvokePattern.Pattern;
        else if (operation == "write") required = ValuePattern.Pattern;
        else if (operation != "read") throw new InvalidOperationException("Unsupported desktop operation.");
        var matches = FindExact(roots, process, name, required);
        if (matches.Count != 1)
            throw new InvalidOperationException("The named control is missing or ambiguous.");
        var control = matches[0];
        var window = guards.Count == 0 ? null : ScopeWindow(control, pid);
        var resolved = new List<KeyValuePair<AutomationElement, string>>();
        foreach (var guard in guards)
        {
            var nodes = FindExact(roots, process, guard.Key, null);
            if (nodes.Count != 1)
                throw new InvalidOperationException("The account or target could not be verified.");
            var guardWindow = ScopeWindow(nodes[0], pid);
            if (window == null || guardWindow == null || !Automation.Compare(window, guardWindow))
                throw new InvalidOperationException("A guard belongs to a different window.");
            if (operation != "read" && Automation.Compare(nodes[0], control)
                    && !(operation == "write" && guard.Key == name))
                throw new InvalidOperationException("Cannot act on a guard control.");
            if (resolved.Exists(previous => Automation.Compare(previous.Key, nodes[0])))
                throw new InvalidOperationException("Guard selectors resolve to the same control.");
            resolved.Add(new KeyValuePair<AutomationElement, string>(nodes[0], (string)guard.Value));
        }
        VerifyGuards(resolved);
        if (!Matches(control.Current, name) || control.Current.ProcessId != pid)
            throw new InvalidOperationException("The target control is no longer available.");
        if (operation == "read")
        {
            object observed = Read(control);
            VerifyGuards(resolved);
            return observed;
        }
        if (!control.Current.IsEnabled)
            throw new InvalidOperationException("The target control is disabled.");
        if (operation == "invoke")
        {
            var invoker = (InvokePattern)control.GetCurrentPattern(InvokePattern.Pattern);
            dispatchStarted = true;
            invoker.Invoke();
        }
        else
        {
            var field = (ValuePattern)control.GetCurrentPattern(ValuePattern.Pattern);
            if (field.Current.IsReadOnly) throw new InvalidOperationException("The control is read-only.");
            field.SetValue(value);
        }
        return null;
    }

    private static AutomationElement ScopeWindow(AutomationElement element, int pid)
    {
        for (int i = 0; i < 80 && element != null && element.Current.ProcessId == pid; i++)
        {
            if (element.Current.ControlType == ControlType.Window) return element;
            element = TreeWalker.RawViewWalker.GetParent(element);
        }
        return null;
    }

    private static void VerifyGuards(IEnumerable<KeyValuePair<AutomationElement, string>> guards)
    {
        foreach (var guard in guards)
            if (Read(guard.Key) != guard.Value)
                throw new InvalidOperationException("The account or target could not be verified.");
    }

    private static object Request(int pid, string operation, string name, string value, int limit,
                                  Dictionary<string, object> guards, ref bool dispatchStarted)
    {
        var process = new PropertyCondition(AutomationElement.ProcessIdProperty, pid);
        var roots = AutomationElement.RootElement.FindAll(TreeScope.Children, process);
        bool raw = operation == "raw-probe" || operation == "raw-catalog";
        bool withCatalog = operation == "catalog" || operation == "raw-catalog";
        if (!raw && operation != "probe" && !withCatalog)
            return Operate(roots, process, pid, operation, name, value, guards, ref dispatchStarted);
        var queue = new Queue<AutomationElement>();
        if (raw)
        {
            using (var selected = Process.GetProcessById(pid))
            {
                if (selected.MainWindowHandle != IntPtr.Zero)
                {
                    var main = AutomationElement.FromHandle(selected.MainWindowHandle);
                    if (main.Current.ProcessId == pid) queue.Enqueue(main);
                }
            }
        }
        else
            foreach (AutomationElement root in roots) queue.Enqueue(root);
        int rootCount = queue.Count;
        var roles = new Dictionary<string, int>();
        var catalog = new List<object>();
        int values = 0, text = 0, invokable = 0;
        int visited = 0;
        bool truncated = false;
        while (queue.Count > 0 && visited < limit)
        {
            var element = queue.Dequeue();
            var current = element.Current;
            if (current.ProcessId != pid) continue;
            visited++;
            string role = current.ControlType.ProgrammaticName.Replace("ControlType.", "");
            int count;
            roles.TryGetValue(role, out count);
            roles[role] = count + 1;
            bool hasValue = Supports(element, ValuePattern.Pattern);
            bool hasText = Supports(element, TextPattern.Pattern);
            bool canInvoke = Supports(element, InvokePattern.Pattern);
            if (hasValue) values++;
            if (hasText) text++;
            if (canInvoke) invokable++;
            if (withCatalog && (!String.IsNullOrEmpty(current.Name) || !String.IsNullOrEmpty(current.AutomationId)))
                catalog.Add(new { role = role, name = current.Name, id = current.AutomationId,
                                  value = hasValue, text = hasText, invoke = canInvoke });
            foreach (AutomationElement child in Children(element, process, raw))
            {
                if (visited + queue.Count >= limit)
                {
                    truncated = true;
                    break;
                }
                queue.Enqueue(child);
            }
        }
        bool complete = !truncated && queue.Count == 0;
        return new { roots = rootCount, controls = visited, roles = roles, complete = complete,
                     view = raw ? "raw" : "process",
                     patterns = new { value = values, text = text, invoke = invokable },
                     catalog = withCatalog ? catalog : null };
    }

    private static IEnumerable<AutomationElement> Children(AutomationElement element,
                                                            AutomationCondition process, bool raw)
    {
        if (raw)
        {
            var walker = TreeWalker.RawViewWalker;
            for (var child = walker.GetFirstChild(element); child != null; child = walker.GetNextSibling(child))
                yield return child;
        }
        else
            foreach (AutomationElement child in element.FindAll(TreeScope.Children, process))
                yield return child;
    }

    private static TextBox AddField(StackPanel panel, string name, string text, bool readOnly)
    {
        var field = new TextBox { Text = text, IsReadOnly = readOnly, MinHeight = 28 };
        AutomationProperties.SetName(field, name);
        panel.Children.Add(field);
        return field;
    }

    private static void ShowFixture(bool transport)
    {
        var panel = new StackPanel();
        var input = AddField(panel, "Input", "", false);
        var result = AddField(panel, "Result", "initial", true);
        var count = AddField(panel, "Apply count", "0", true);
        AddField(panel, "Account", transport ? "80001" : "test-account", true);
        var target = AddField(panel, "Target", transport ? "80002" : "test-target", true);
        AddField(panel, "Ambiguous", "first", false);
        AddField(panel, "Ambiguous", "second", false);
        var history = AddField(panel, "History", transport ? "Peer: baseline" : "previous event", true);
        history.AcceptsReturn = true;
        var apply = new Button { Content = "Apply" };
        var send = new Button { Content = "Send" };
        var finish = new Button { Content = "Finish history line" };
        TextBox authors = transport ? AddField(panel, "Authors", "80002", true) : null;
        int clicks = 0;
        apply.Click += delegate { result.Text = input.Text; count.Text = (++clicks).ToString(); };
        send.Click += delegate {
            history.Text += "\n" + (transport ? "Self: " : "") + input.Text;
            if (authors != null) authors.Text += "\n80001";
        };
        finish.Click += delegate { history.Text += "\n"; };
        panel.Children.Add(apply);
        panel.Children.Add(send);
        panel.Children.Add(finish);
        if (transport)
        {
            var incoming = new Button { Content = "Inject peer message" };
            incoming.Click += delegate {
                history.Text += "\nPeer: inbound " + target.Text;
                authors.Text += "\n80002";
            };
            var group = new Button { Content = "Switch to fixture group" };
            group.Click += delegate {
                target.Text = "80003";
                history.Text = "Peer: group baseline";
                authors.Text = "80002";
            };
            panel.Children.Add(incoming);
            panel.Children.Add(group);
        }
        // This window is driven only by UI Automation. Keep desktop input from triggering its buttons.
        var window = new Window { Title = "QQ native driver test fixture", Content = panel, Width = 420,
                                  Height = 460, ShowInTaskbar = false, ShowActivated = false,
                                  Focusable = false, IsHitTestVisible = false };
        new Application().Run(window);
    }
}
