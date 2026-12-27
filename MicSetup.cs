// Local, one-time administrator setup for this user's two-action helper.
// Only the compiled resource below is installed. No external path or command
// is accepted. There is no logon trigger, password, service or network port.
using System;
using System.IO;
using System.Reflection;
using System.Security.Principal;
using System.Security.AccessControl;
using System.Runtime.InteropServices;
[assembly: AssemblyTitle("Skydive Remote microphone setup")]
[assembly: AssemblyDescription("Install or remove the local Skydive mic shortcut")]
internal static class Setup {
    const string Name="Skydive Remote - Mic shortcut";
    const string Description="Allows the signed-in Skydive Remote host to start or stop a verified Skydive task. No network or microphone recording.";
    static string Folder=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Skydive Remote");
    static string Target=Path.Combine(Folder,"SkydiveMic.exe");
    static SecurityIdentifier Group(WellKnownSidType id) { return new SecurityIdentifier(id,null); }
    static void Grant(DirectorySecurity acl,WellKnownSidType id,FileSystemRights rights) {
        acl.AddAccessRule(new FileSystemAccessRule(Group(id),rights,
            InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit,
            PropagationFlags.None,AccessControlType.Allow));
    }
    static void CreateFolder() {
        var acl=new DirectorySecurity();
        acl.SetAccessRuleProtection(true,false);
        acl.SetOwner(Group(WellKnownSidType.BuiltinAdministratorsSid));
        Grant(acl,WellKnownSidType.BuiltinAdministratorsSid,FileSystemRights.FullControl);
        Grant(acl,WellKnownSidType.LocalSystemSid,FileSystemRights.FullControl);
        Grant(acl,WellKnownSidType.BuiltinUsersSid,FileSystemRights.ReadAndExecute);
        Directory.CreateDirectory(Folder,acl);
    }
    static bool SafeFolder() {
        if(!Directory.Exists(Folder) || (File.GetAttributes(Folder)&FileAttributes.ReparsePoint)!=0)return false;
        var acl=Directory.GetAccessControl(Folder);
        if(!acl.AreAccessRulesProtected ||
           !acl.GetOwner(typeof(SecurityIdentifier)).Equals(Group(WellKnownSidType.BuiltinAdministratorsSid)))return false;
        foreach(FileSystemAccessRule r in acl.GetAccessRules(true,true,typeof(SecurityIdentifier))) {
            if(r.AccessControlType!=AccessControlType.Allow)continue;
            if(r.IdentityReference.Equals(Group(WellKnownSidType.BuiltinAdministratorsSid)) ||
               r.IdentityReference.Equals(Group(WellKnownSidType.LocalSystemSid)))continue;
            if((r.FileSystemRights&~(FileSystemRights.ReadAndExecute|FileSystemRights.Synchronize))!=0)return false;
        }
        return true;
    }
    static int Main(string[] args) {
        if(args.Length!=1 || (args[0]!="--install" && args[0]!="--remove" && args[0]!="--check"))return 1;
        bool test=args[0]=="--check";
        var user=WindowsIdentity.GetCurrent();
        if(!Environment.Is64BitProcess || (!test && !new WindowsPrincipal(user).IsInRole(WindowsBuiltInRole.Administrator)))return 2;
        bool madeFolder=false,madeFile=false,registered=false;
        int step=10;
        try {
            dynamic service=Activator.CreateInstance(Type.GetTypeFromProgID("Schedule.Service"));
            service.Connect();
            dynamic root=service.GetFolder(@"\");
            dynamic existing=null;
            try {existing=root.GetTask(Name);}
            catch(Exception err) {if(err.HResult!=unchecked((int)0x80070002))throw;}
            if(args[0]=="--remove") {
                if(existing==null || !SafeFolder() || existing.Definition.Actions.Count!=1 ||
                   !String.Equals((string)existing.Definition.Actions[1].Path,Target,StringComparison.OrdinalIgnoreCase) ||
                   existing.Definition.Actions[1].Arguments!="--host")return 21;
                if(existing.State==4)return 22; // Stop the host before removing its helper.
                root.DeleteTask(Name,0);
                File.Delete(Target);
                if(Directory.GetFileSystemEntries(Folder).Length==0)Directory.Delete(Folder);
                return 0;
            }
            if(existing!=null || File.Exists(Target))return 11;
            if(!test) {
            step=12;
            if(!Directory.Exists(Folder)){CreateFolder();madeFolder=true;}
            if(!SafeFolder() || Directory.GetFileSystemEntries(Folder).Length!=0)return 13;
            step=14;
            using(var source=Assembly.GetExecutingAssembly().GetManifestResourceStream("FixedMic"))
            using(var output=new FileStream(Target,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
                madeFile=true;
                source.CopyTo(output);
                output.Flush(true);
            }
            }
            step=15;
            dynamic task=service.NewTask(0);
            task.RegistrationInfo.Description=Description;
            string sid=user.User.Value;
            task.Principal.UserId=sid;
            task.Principal.LogonType=3; // Only this user's interactive sign-in.
            task.Principal.RunLevel=1;
            task.Settings.ExecutionTimeLimit="PT0S";
            task.Settings.MultipleInstances=2;
            task.Settings.AllowDemandStart=true;
            task.Settings.DisallowStartIfOnBatteries=false;
            task.Settings.StopIfGoingOnBatteries=false;
            task.Settings.Enabled=true;
            dynamic action=task.Actions.Create(0);
            action.Path=Target;
            action.Arguments="--host";
            action.WorkingDirectory=Folder;
            // Administrators and SYSTEM can maintain the task. The ordinary
            // user may only read and run it. Never overwrite another task.
            string permissions="O:BAD:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GRGX;;;"+sid+")";
            if(test) {
                var descriptor=new RawSecurityDescriptor(permissions);
                return descriptor.DiscretionaryAcl.Count==3 && task.Actions.Count==1 &&
                    task.Triggers.Count==0 && task.Principal.RunLevel==1 &&
                    Assembly.GetExecutingAssembly().GetManifestResourceStream("FixedMic")!=null ? 0 : 17;
            }
            step=16;
            root.RegisterTaskDefinition(Name,task,0x12,sid,null,3,permissions);
            registered=true;
            return 0;
        } catch(Exception) {return step;}
        finally {
            if(!registered){
                try {
                    if(madeFile)File.Delete(Target);
                    if(madeFolder && Directory.GetFileSystemEntries(Folder).Length==0)Directory.Delete(Folder);
                }catch(Exception){}
            }
        }
    }
}
