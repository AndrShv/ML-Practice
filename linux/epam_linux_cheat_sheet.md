EPAM Linux Lab: Полный справочник команд и схем
================================================

Оглавление
----------
1. Как устроен наш контейнер и почему он не поднимался
2. Справка, навигация и работа с файлами
3. Переменные окружения, просмотр логов и поиск (`find`, `grep`, `xargs`, `locate`)
4. Пакетные менеджеры, `alternatives`, сервисы (`init.d` / `systemd`) и `cron`
5. Права доступа (DAC), спецбиты (SUID/SGID/Sticky), `chattr` и SELinux (MAC)
6. Сеть: `ifconfig`, `ip`, маршрутизация, конфиги и NSS
7. Фаерволы: `firewalld`, зоны и `iptables` / `netfilter`
8. Удалённый доступ: SSH-ключи, `scp`, `sftp`, Bastion/Jump-хост
9. Мониторинг, управление процессами и логи
10. Архивы и сжатие (`tar`, `gzip`, `bzip2`, `xz`, `zip` / `unzip`)

================================================================================
1. Как устроен наш контейнер и почему он не поднимался
================================================================================

Схема работы `epam-linux-lab` на macOS (ARM64)
----------------------------------------------

  [ macOS: /Users/andrshv/.../linux/lab-data ]
                       ^
                       |  (Docker volume: -v ...:/lab)
                       v
  +----------------------------------------------------------+
  | Docker Container: epam-linux-lab (ubuntu:24.04, arm64)   |
  |                                                          |
  |  ENTRYPOINT: /bin/bash /usr/local/bin/lab-entrypoint.sh  |
  |      |                                                   |
  |      +--> если /lab пуст: создаёт logs/ src/ backup/     |
  |      +--> exec "$@"  (запускает основной процесс PID 1)  |
  |                                                          |
  |  CMD: sleep infinity  (держит контейнер живым в фоне)    |
  +----------------------------------------------------------+
                       ^
                       |  (docker exec -it epam-linux-lab bash)
                       v
              [ Твой терминал zsh ]

Почему контейнер не поднимался
------------------------------
1. Docker Engine недоступен (`permission denied` для `docker.sock`): сначала нужно запустить Docker Desktop и дождаться статуса "Docker Engine is running".
2. В `lab-entrypoint.sh` случайно попали команды создания файла (`cd /Users/...`, `rm -f ...`, `cat <<'EOF'`), которых нет внутри Linux-контейнера.
3. При запуске в фоне (`-d`) обычный `CMD ["bash"]` без интерактивного терминала сразу завершается. Для фона нужен долгоживущий процесс: `sleep infinity`.

Последовательность пересборки и запуска
---------------------------------------
# 1. Перейди в каталог с Dockerfile.
cd /Users/andrshv/PycharmProjects/ML_Practice/linux

# 2. Удали старый контейнер, если он уже есть.
docker rm -f epam-linux-lab 2>/dev/null || true

# 3. Пересобери образ без кэша (если менялся Dockerfile или entrypoint).
docker build --no-cache --tag epam-linux-lab .

# 4. Запусти контейнер в фоне с volume и постоянным процессом.
docker run --detach --name epam-linux-lab \
  --volume "/Users/andrshv/PycharmProjects/ML_Practice/linux/lab-data:/lab" \
  epam-linux-lab sleep infinity

# 5. Проверь, что контейнер работает.
docker ps --filter name=epam-linux-lab

# 6. Зайди внутрь в интерактивный bash.
docker exec --interactive --tty epam-linux-lab bash

Диагностика, если контейнер снова упал
--------------------------------------
docker ps -a --filter name=epam-linux-lab
docker logs epam-linux-lab
docker inspect epam-linux-lab --format '{{.State.Status}} exit={{.State.ExitCode}} error={{.State.Error}}'


================================================================================
2. Справка, навигация и работа с файлами
================================================================================

Справка
-------
man cat                  # системный мануал по команде cat (в minimal-образе Docker может быть вырезан)
man -k archive           # поиск по описаниям man-страниц
man -f ls                # краткое однострочное описание
info cat                 # подробная документация в формате GNU
cat --help               # быстрая справка по флагам (работает всегда)

Навигация и каталоги
--------------------
pwd                      # показать текущий путь
cd /                     # перейти в корень
cd ..                    # на уровень выше
cd ~                     # в домашний каталог ($HOME)
cd -                     # вернуться в предыдущий каталог
ls -la                   # подробный список + скрытые файлы (начинающиеся с .)
ls -lh                   # человекочитаемые размеры (K, M, G)
ls -lt                   # сортировка по времени изменения (сначала новые)
ls -lSh                  # сортировка по размеру (сначала крупные)
tree /lab                # наглядное дерево каталогов

Создание, копирование, перемещение, удаление
--------------------------------------------
touch file.txt                         # создать пустой файл или обновить время
touch -d "next Friday" future.txt      # задать метку времени вручную
mkdir -p /lab/dir/test{1..3}/empty     # создать вложенные папки (со скобками)
mkdir -m 750 secret_dir                # создать каталог сразу с правами 750
cp -rp src/ backup/                    # рекурсивно скопировать с сохранением прав/дат
cp -i a.txt b.txt                      # спрашивать подтверждение перед перезаписью
mv -b -S ".old" old.txt new.txt        # переместить/переименовать с бэкапом
mv -u a.txt b.txt                      # обновлять только если источник новее
cat 1.txt 2.txt > 3.txt                # склеить файлы в один
rmdir empty_dir                        # удалить только ПУСТОЙ каталог
rm -rf dir/                            # рекурсивно удалить без подтверждений
rm -iv file.txt                        # удалять с подтверждением и выводом
shred file.txt                         # перезаписать содержимое для безопасного удаления


================================================================================
3. Переменные окружения, просмотр логов и поиск
================================================================================

Переменные окружения
--------------------
MY_VAR="hello"                         # локальная переменная шелла (без пробелов вокруг =)
export MY_VAR="hello"                  # экспортировать в дочерние процессы
printenv MY_VAR                        # вывести значение переменной окружения
env                                    # список всех переменных окружения
env LAB_MODE=test bash -c 'echo $LAB_MODE'  # запустить команду с временной переменной
set                                    # показать переменные окружения, локальные и функции
unset MY_VAR                           # удалить переменную

Просмотр файлов и логов
-----------------------
more /lab/logs/sys.log                 # простой постраничный просмотр
less /lab/logs/sys.log                 # просмотр вперёд/назад (/поиск, ?назад, n/N)
head -n 5 /lab/logs/sys.log            # первые 5 строк
tail -n 10 /lab/logs/sys.log           # последние 10 строк
tail -f /lab/logs/sys.log              # следить за дописываемыми строками в реальном времени

Поиск файлов, текста и `xargs`
------------------------------
find /lab/src -type f -name "*.txt"    # поиск файлов по имени в реальном времени
find /lab/logs -name "*.tmp" -exec rm {} \;  # найти и выполнить команду над каждым
grep -rn "ERROR" /lab/logs             # рекурсивный поиск с номерами строк
updatedb                               # обновить индекс для plocate/locate
locate sys.log                         # мгновенный поиск по индексу

Схема работы `xargs`:
  [ find / поток строк (stdin) ]  --->  | xargs -0 -I{} cmd {} |  --->  [ cmd arg1; cmd arg2; ... ]

printf "a.txt\nb.txt\nmy note.txt\n" | tr '\n' '\0' | xargs -0 -I{} touch "/lab/src/{}"
# -0 (--null) безопасен для пробелов, кавычек и спецсимволов в именах файлов
# -P 4 запускает до 4 процессов параллельно


================================================================================
4. Пакетные менеджеры, `alternatives`, сервисы и `cron`
================================================================================

Пакетные менеджеры
------------------
Семейство        | Формат | Инструменты
-----------------+--------+-----------------------------------------------------
Debian / Ubuntu  | .deb   | dpkg, apt, apt-get, apt-cache
Red Hat / CentOS | .rpm   | rpm, yum (в новых версиях dnf)

Основные команды Debian/Ubuntu:
apt-get update                         # обновить список пакетов из /etc/apt/sources.list(.d)
apt-get install -y tree                # установить пакет
apt-get remove <pkg>                   # удалить пакет (конфиги могут остаться)
apt-get purge <pkg>                    # удалить пакет вместе с конфигами
apt-cache search <word>                # поиск пакета
apt-cache show <pkg>                   # информация о пакете
apt-cache depends <pkg>                # зависимости пакета

Alternatives (выбор версии программы по умолчанию)
--------------------------------------------------
update-alternatives --install <link> <name> <path> <priority>
update-alternatives --config java      # интерактивный выбор версии Java
update-alternatives --display java     # текущее состояние симлинков
update-alternatives --auto java        # вернуть автовыбор по приоритету

Сервисы: `init.d` vs `systemd`
------------------------------
Legacy init.d:  /etc/init.d/<service> {start|stop|reload|restart}
systemd:        systemctl start|stop|restart|reload|status|is-active <name.service>
                systemctl list-units --type service --all
Примечание: в обычном Docker-контейнере без systemd в роли PID 1 команда systemctl не работает.

Планировщик `cron`
------------------
Формат расписания (5 полей):
  +------------- минута (0 - 59)
  | +----------- час (0 - 23)
  | | +--------- день месяца (1 - 31)
  | | | +------- месяц (1 - 12)
  | | | | +----- день недели (0 - 7, 0 и 7 = Вс)
  | | | | |
  * * * * *  /lab/scripts/tick.sh

Примеры:
  0 2 * * *    — каждый день в 02:00
  */10 * * * * — каждые 10 минут

crontab -e                             # редактировать задачи текущего пользователя
crontab -u <user> -e                   # редактировать задачи другого пользователя
crontab -l                             # посмотреть текущее расписание


================================================================================
5. Права доступа (DAC), спецбиты, `chattr` и SELinux (MAC)
================================================================================

Как читать `ls -l` и переводить в восьмеричную форму
----------------------------------------------------
  -   rwx   r-x   ---
  |   |||   |||   |||
  |   |||   |||   +---> other (остальные): 0 = ---
  |   |||   +---------> group (группа):    5 = 4+0+1 = r-x
  |   +---------------> user (владелец):   7 = 4+2+1 = rwx
  +-------------------> тип (- файл, d каталог, l симлинк)

  r (read)    = 4
  w (write)   = 2
  x (execute) = 1
  Итог: rwxr-x--- = 750

Смена владельца, группы и прав
------------------------------
chown user /home/myfolder              # сменить владельца
chgrp mytestgroup test.t               # сменить группу-владельца
chmod 755 test.t                       # задать rwxr-xr-x
chmod g=rw,o-r test.t                  # символьная запись

Специальные биты (SUID, SGID, Sticky bit)
-----------------------------------------
Бит    | Цифра | Символ   | Действие
-------+-------+----------+------------------------------------------------------
SUID   | 4000  | s (user) | Файл запускается с правами владельца файла (euid)
SGID   | 2000  | s (grp)  | Для папки: новые файлы наследуют группу папки
Sticky | 1000  | t (oth)  | В общих папках (/tmp) удалять можно только свои файлы

chmod 4555 <file>                      # установить SUID
chmod 2555 <dir>                       # установить SGID
chmod +t <dir>  /  chmod 1700 <dir>    # установить Sticky bit
chmod -t <dir>  /  chmod 0700 <dir>    # снять Sticky bit

Атрибуты ФС (`lsattr` / `chattr`)
---------------------------------
lsattr -d /path                        # показать спец-атрибуты
chattr +i /sbin/lilo.conf              # immutable: нельзя изменить/удалить даже root
chattr -i /sbin/lilo.conf              # снять immutable
chattr +a file.log                     # append-only: только дозапись
chattr +A file                         # не обновлять atime при чтении
chattr +s file                         # перезаписывать нулями при удалении

SELinux (MAC поверх DAC, в основном RHEL/CentOS)
------------------------------------------------
Режимы: Enforcing (блокирует + логирует) | Permissive (только логирует) | Disabled
getenforce                             # текущий режим
sestatus                               # подробный статус
cat /etc/selinux/config                # основной конфиг
semodule -l                            # загруженные модули политик
semanage boolean -l                    # список булевых флагов
getsebool ftpd_anon_write              # проверить флаг
setsebool ftpd_anon_write on           # включить флаг (добавь -P для постоянства)


================================================================================
6. Сеть: `ifconfig`, `ip`, маршрутизация, конфиги и NSS
================================================================================

Интерфейсы и маршруты
---------------------
ifconfig -a                            # все интерфейсы (legacy, пакет net-tools)
ip addr show dev eth1                  # IP, MAC, MTU, состояние (стандарт iproute2)
ip address add 192.168.2.223/24 dev eth1
ip route                               # таблица маршрутизации
ip route add 192.0.2.0/24 via 10.0.0.3 dev eth0

Сравнение конфигов
------------------
Параметр        | Red Hat (legacy)                         | Debian / Ubuntu
----------------+------------------------------------------+-------------------------------
Интерфейсы      | /etc/sysconfig/network-scripts/ifcfg-*   | /etc/network/interfaces (или Netplan)
Имя хоста       | /etc/hostname                            | /etc/hostname
DNS-резолверы   | /etc/resolv.conf                         | /etc/resolv.conf

NSS (/etc/nsswitch.conf) — порядок поиска баз
---------------------------------------------
hosts:  files dns    # сначала искать в /etc/hosts, потом спрашивать DNS
passwd: files ldap   # сначала локальный /etc/passwd, потом LDAP


================================================================================
7. Фаерволы: `firewalld`, зоны и `iptables` / `netfilter`
================================================================================

Схема архитектуры (упрощённо из курса)
---------------------------------------
  [ system-config-firewall ]     [ firewall-config ]   [ firewall-cmd ]
              |                           |                   |
              v                           +---------+---------+
      [ iptables (service) ]                        v
              |                            [ firewalld daemon ]
              +--------------------+----------------+
                                   v
                         [ iptables (command) ]
                                   |
                                   v
                         [ kernel (netfilter) ]

Зоны `firewalld` (от минимального доверия к максимальному)
----------------------------------------------------------
drop -> block -> public -> external (NAT) -> internal / dmz -> work -> home -> trusted

Основные команды `firewall-cmd`
-------------------------------
firewall-cmd --get-services
firewall-cmd --info-service=ftp
firewall-cmd --panic-on / --panic-off
firewall-cmd --zone=external --add-masquerade --permanent
firewall-cmd --zone=external --add-forward-port=port=22:proto=tcp:toport=3753
firewall-cmd --reload


================================================================================
8. Удалённый доступ: SSH-ключи, `scp`, `sftp`, Bastion/Jump-хост
================================================================================

Схема подключения через Bastion / Jump-хост
-------------------------------------------
  [ Твой Mac ] ---SSH---> [ Bastion (public subnet) ] ---SSH---> [ Private EC2/VM ]
       |
       +-- (~/.ssh/id_rsa, права 600) --------> на сервере: ~/.ssh/authorized_keys

Ключи и базовое подключение
---------------------------
ssh-keygen -t rsa                      # сгенерировать пару ключей
chmod 600 ~/.ssh/id_rsa                # обязательные строгие права на приватный ключ
ssh -i ~/.ssh/lab.pem -p 22 user@host  # вход по ключу
ssh -t user@host sudo ls /root         # -t даёт TTY для команд с sudo
ssh -v user@host                       # подробная отладка подключения
ssh -N ...                             # только туннель/проброс портов без шелла
ssh user@host < script.sh              # выполнить локальный скрипт на удалённом хосте

Копирование файлов
------------------
scp file.txt user@host:/folder/        # с локальной машины на сервер
scp user@host:/home/user/file.txt .    # с сервера к себе
sftp access@192.168.0.14               # интерактивный перенос файлов

Jump-хост и `~/.ssh/config`
---------------------------
# Через ProxyCommand:
ssh -i ~/.ssh/lab.pem \
  -o "ProxyCommand ssh -W %h:%p -i key_jump.pem jump_user@jump.host" \
  user@private.host

# Файл ~/.ssh/config (права 600):
Host myserver
  HostName 192.168.1.10
  User daenerys
  Port 7654
  IdentityFile ~/.ssh/targaryen.key


================================================================================
9. Мониторинг, управление процессами и логи
================================================================================

Управление процессами
---------------------
ps aux                                 # снимок всех процессов
ps -ef --forest                        # дерево процессов (кто кого породил)
ps -eo pid,ppid,stat,%cpu,%mem,comm --sort=-%mem | head -n 15
pgrep -a sleep                         # найти PID и команду по имени
top                                    # живой мониторинг (P=CPU, M=RAM, k=kill, q=выход)

Сигналы процессам:
  kill <PID>                           # SIGTERM (15) — мягкое завершение
  kill -9 <PID>                        # SIGKILL (9)  — принудительное убийство
  kill -HUP <PID>                      # SIGHUP (1)   — перечитать конфиг (для демонов)
  pkill -f <pattern>                   # отправить сигнал по шаблону команды

Мониторинг CPU (`lscpu`, `mpstat`, `sar`)
-----------------------------------------
Формула: CPU(s) = Socket(s) * Core(s) per socket * Thread(s) per core

lscpu                                  # архитектура, сокеты, ядра, потоки, NUMA
nproc                                  # число доступных логических CPU
mpstat -P ALL 1 2                      # загрузка по каждому ядру (нужен пакет sysstat)
sar -P ALL 1 2                         # периодическая/историческая статистика CPU

Ключевые метрики CPU:
  %usr / %user   — пользовательские процессы
  %nice          — процессы с изменённым приоритетом (nice)
  %sys / %system — работа ядра (syscalls, драйверы)
  %iowait        — ожидание завершения I/O (диск/сеть)
  %steal         — время, отобранное гипервизором (актуально для VM/облака)
  %idle          — простой CPU

Мониторинг памяти
-----------------
free -h                                # сводка RAM и swap (смотри на 'available', не 'free')
grep -E 'MemTotal|MemFree|MemAvailable|Buffers|Cached|Swap' /proc/meminfo
vmstat 1 5                             # динамика: si/so (swap in/out), bi/bo (блоки диска)

Мониторинг дисков и файловых систем (storage)
---------------------------------------------
df -hT                                 # свободное место и тип ФС
df -i                                  # использование inode (бывает место есть, inode = 0)
du -sh /lab/* | sort -h                # размер папок по возрастанию
lsblk                                  # дерево блочных устройств и разделов
findmnt -l                             # все точки монтирования и их опции
iostat -xz 1 2                         # задержка (await), IOPS (r/s, w/s), %util (sysstat)

Логи и ротация
--------------
Основные пути в /var/log/:
  /var/log/syslog   (Ubuntu/Debian)  | /var/log/messages (RHEL/CentOS)
  /var/log/auth.log (Ubuntu/Debian)  | /var/log/secure   (RHEL/CentOS)
  /var/log/dmesg                     | сообщения ядра при загрузке

tail -f /lab/logs/sys.log              # смотреть новые строки в реальном времени
less /lab/logs/sys.log                 # просмотр больших логов (Shift+F = tail -f)
grep -i -C 2 "error" /lab/logs/sys.log # фильтр с 2 строками контекста до и после

systemd-journald (на VM/хостах с systemd; внутри обычного Docker не работает):
  journalctl -u ssh -f                 # живой лог сервиса ssh
  journalctl -p err -b                 # ошибки с текущей загрузки
  journalctl --since "1 hour ago"      # фильтр по времени

logrotate (/etc/logrotate.conf, /etc/logrotate.d/) — ротация и сжатие старых логов.
С Mac логи самого контейнера: docker logs -f epam-linux-lab


================================================================================
10. Архивы и сжатие (`tar`, `gzip`, `bzip2`, `xz`, `zip` / `unzip`)
================================================================================

Как устроено архивирование в Linux
----------------------------------
  [ Файлы и папки ]
          |
          +--> tar (склеивает в один поток + права/владельцы/пути) -> .tar
                   |
                   +--> -z (gzip)  -> .tar.gz  / .tgz   (быстро, стандарт де-факто)
                   +--> -j (bzip2) -> .tar.bz2 / .tbz2  (сильнее, медленнее)
                   +--> -J (xz)    -> .tar.xz  / .txz   (максимальное сжатие)

  Важно: `more` / `cat` не предназначены для просмотра `.tar.gz` — на экране будет
  бинарный мусор или пустой вывод.

Основные команды `tar`
----------------------
# Создать архив (.tar.gz) из каталога src-copy (правильно: -C задаёт базу)
tar -czvf /lab/backup/src-copy.tar.gz -C /lab/backup src-copy

# Посмотреть содержимое архива БЕЗ распаковки
tar -tzvf /lab/backup/src-copy.tar.gz
tar -tzf  /lab/backup/src-copy.tar.gz          # только список путей

# Прочитать один файл из архива в stdout без распаковки всей папки
tar -xzOf /lab/backup/src-copy.tar.gz src-copy/app.txt

# Распаковать архив в конкретную папку
mkdir -p /tmp/restore
tar -xzvf /lab/backup/src-copy.tar.gz -C /tmp/restore

# Другие алгоритмы сжатия
tar -cjvf archive.tar.bz2 dir/                 # bzip2
tar -cJvf archive.tar.xz  dir/                 # xz
tar -tvf  archive.tar                          # просмотр несжатого .tar

Флаги `tar`
-----------
  -c  create   — создать архив
  -x  extract  — распаковать архив
  -t  list     — показать содержимое без распаковки
  -z  gzip     — сжатие/распаковка .gz
  -j  bzip2    — сжатие/распаковка .bz2
  -J  xz       — сжатие/распаковка .xz
  -v  verbose  — подробный вывод
  -f  file     — путь к файлу архива (всегда перед именем файла)
  -C  dir      — перейти в каталог перед выполнением
  -O  stdout   — вывести извлечённый файл в стандартный поток

Одиночное сжатие и `zip` / `unzip`
----------------------------------
gzip file.log                  # сжать в file.log.gz (исходный файл удаляется)
gzip -k file.log                 # сжать, сохранив исходный файл
gunzip file.log.gz               # распаковать

zip -r backup.zip /lab/src       # создать zip-архив каталога
unzip -l backup.zip              # посмотреть содержимое zip без распаковки
unzip backup.zip -d /tmp/out     # распаковать в каталог

Частые ошибки и диагностика
---------------------------
1. `gzip: stdin: unexpected end of file`
   Причина: архив пустой (0 байт), обрезан или прерван при записи.
   Проверка:
     ls -la /lab/backup/
     file /lab/backup/src-copy.tar.gz
   Лечение: удалить битый файл (`rm -f ...`) и пересобрать `tar -czvf`.

2. Случайный пустой файл от `touch`
   `touch cp /lab/backup/src-copy /lab/backup/src-copy.tar.gz` создаёт пустые
   файлы (в том числе лишний `/cp`), но НЕ копирует и НЕ архивирует.
   Уборка: `rm -f /cp`.

3. Архив «в себя»
   Не создавай `tar -czf src/backup.tar.gz src`, иначе архив попытается
   упаковать сам себя. Клади архив в отдельный каталог (`/lab/backup/`).