import os
import ctypes
import sys
import win32security
import win32profile
import win32api
import wmi
import shutil
from datetime import datetime, timedelta


# /----------------------------------------------------------------------------/   
# LOG_FILE 程序运行日志文件路径，可自行修改,（确保路径存在）
# EXCLUDED_USERS 需要保留的用户列表，可自行添加、修改，使用英文逗号分隔;不区分大小写。
# KEEP_DAYS 保留最近多少天内有过登录的用户和配置文件
# SPECIAL_FOLDERS 需要删除的文件夹列表，程序会尝试删除这些文件夹及其内容
# /----------------------------------------------------------------------------/   

# 
# 配置区域 ==============================================================
LOG_FILE = r'D:\Logs\ProfileCleaner.log'
EXCLUDED_USERS = ['Administrator','rs','DefaultAccount','Guest','WDAGUtilityAccount']
KEEP_DAYS = 1
SPECIAL_FOLDERS = [
    r'C:\360极速浏览器下载',
    r'C:\临时',
    r'C:\Temp',
    r'C:\临时文件', 
    # r'X:\文件夹名字',  如果有其他特殊文件夹需要清理，可以在这里添加
]
# =======================================================================

def rotate_log_file():
    """日志轮转：当日志文件大于20MB时，重命名为带时间戳的备份文件"""
    if os.path.exists(LOG_FILE):
        try:
            size_mb = os.path.getsize(LOG_FILE) / (1024 * 1024)
            if size_mb > 20:
                log_dir = os.path.dirname(LOG_FILE)
                if not os.path.exists(log_dir):
                    os.makedirs(log_dir)
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                backup_file = f"{LOG_FILE}.{timestamp}.bak"
                if os.path.exists(backup_file):
                    os.remove(backup_file)
                os.rename(LOG_FILE, backup_file)
        except Exception as e:
            print(f"日志轮转失败: {e}")

def log(message, level="INFO"):
    """分级日志记录"""
    rotate_log_file()
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with open(LOG_FILE, 'a', encoding='utf-8') as f:
        f.write(f'[{timestamp}] [{level}] {message}\n')

def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except:
        return False

def elevate():
    if not is_admin():
        ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, " ".join(sys.argv), None, None)
        sys.exit()

def get_current_user_sid():
    try:
        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
        user_sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        return win32security.ConvertSidToStringSid(user_sid)
    except Exception as e:
        log(f"获取当前用户SID失败: {e}", "ERROR")
        return None

def delete_user_profile(sid_str):
    try:
        win32profile.DeleteProfile(sid_str, None)
        return True
    except Exception as e:
        log(f"删除配置文件失败 {sid_str}: {e}", "ERROR")
        return False

def clean_special_folders():
    for folder in SPECIAL_FOLDERS:
        try:
            if not os.path.exists(folder):
                log(f"文件夹不存在: {folder}", "WARNING")
                continue

            log(f"开始处理文件夹: {folder}", "INFO")
            if os.path.isdir(folder):
                # 先尝试清空文件夹内容
                for root, dirs, files in os.walk(folder, topdown=False):
                    for name in files:
                        try:
                            file_path = os.path.join(root, name)
                            os.chmod(file_path, 0o777)
                            os.remove(file_path)
                        except Exception as e:
                            log(f"删除文件失败 {file_path}: {e}", "ERROR")
                    for name in dirs:
                        try:
                            dir_path = os.path.join(root, name)
                            os.chmod(dir_path, 0o777)
                            os.rmdir(dir_path)
                        except Exception as e:
                            log(f"删除目录失败 {dir_path}: {e}", "ERROR")
                # 删除主文件夹
                os.rmdir(folder)
                log(f"成功删除文件夹: {folder}", "INFO")
            else:
                os.chmod(folder, 0o777)
                os.remove(folder)
                log(f"成功删除文件: {folder}", "INFO")
        except Exception as e:
            log(f"删除失败 {folder}: {e}", "ERROR")

def should_keep_profile(last_use_time):
    try:
        # WMI时间格式 YYYYMMDDHHMMSS.MMMMMM+UUU
        clean_time = last_use_time.split('.')[0]  # 只取前面的时间部分
        profile_time = datetime.strptime(clean_time, '%Y%m%d%H%M%S')
        return (datetime.now() - profile_time).days < KEEP_DAYS
    except Exception as e:
        log(f"时间解析错误 [{last_use_time}]: {e}", "WARNING")
        return False

def main():
    elevate()
    log("脚本启动", "INFO")
   
    try:
        computer_name = os.getenv('COMPUTERNAME', '').lower()
        current_sid = get_current_user_sid()
        if not current_sid:
            return

        # 使用标准方式创建WMI连接
        c = wmi.WMI()
        
        # 检查WMI服务状态
        try:
            profiles = []
            # 直接获取用户配置文件
            for profile in c.Win32_UserProfile():
                profiles.append(profile)
        except Exception as e:
            log(f"WMI查询失败: {e}", "ERROR")
            return

        for profile in profiles:
            try:
                sid_str = profile.SID
                log(f"处理配置: SID={sid_str}, 特殊={profile.Special}, 加载中={profile.Loaded}", "DEBUG")
                
                if profile.Special or profile.Loaded:
                    continue
                if sid_str == str(current_sid):
                    continue

                # 账户信息查询（失败时继续处理）
                domain = username = None
                try:
                    sid_obj = win32security.ConvertStringSidToSid(sid_str)
                    domain, username, _ = win32security.LookupAccountSid(None, sid_obj)
                except Exception as e:
                    log(f"账户查询失败 {sid_str}: {e}（继续处理）", "WARNING")

                # 跳过本地账户（仅在能获取domain时判断）
                if domain and domain.lower() == computer_name:
                    log(f"跳过本地账户: {domain}\\{username}", "INFO")
                    continue
                
                # 跳过已知用户（仅在能获取username时判断）
                if username and username in EXCLUDED_USERS:
                    log(f"跳过排除用户: {username}", "INFO")
                    continue

                # 保留策略检查
                if profile.LastUseTime and should_keep_profile(profile.LastUseTime):
                    log(f"保留近期配置: {username or '未知用户'} (最后使用: {profile.LastUseTime})", "INFO")
                    continue

                # 执行删除
                log(f"删除用户: {domain or '未知域'}\\{username or sid_str}", "INFO")
                if delete_user_profile(sid_str):
                    log(f"删除成功: {domain or '未知域'}\\{username or sid_str}", "INFO")
                else:
                    log(f"删除失败: {domain or '未知域'}\\{username or sid_str}", "WARNING")

            except Exception as e:
                log(f"处理异常 {sid_str}: {e}", "ERROR")

        log("开始清理特殊文件夹", "INFO")
        clean_special_folders()
    except Exception as e:
        log(f"致命错误: {e}", "ERROR")
    finally:
        log("脚本执行结束\n", "INFO")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"程序异常退出: {e}", "ERROR")
