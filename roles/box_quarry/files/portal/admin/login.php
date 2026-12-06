<?php
session_start();
require __DIR__ . '/../includes/config.php';

$error = '';
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $db = portal_db();
    $user = (string) ($_POST['username'] ?? '');
    $pass = (string) ($_POST['password'] ?? '');
    $stmt = $db->prepare('SELECT password, role FROM users WHERE username = ?');
    $stmt->bind_param('s', $user);
    $stmt->execute();
    $row = $stmt->get_result()->fetch_assoc();
    if ($row && hash_equals($row['password'], md5($pass)) && $row['role'] === 'admin') {
        session_regenerate_id(true);
        $_SESSION['admin'] = $user;
        header('Location: dashboard.php');
        exit;
    }
    $error = 'Invalid username or password.';
}
?>
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Portal administration</title>
  <link rel="stylesheet" href="/assets/style.css">
</head>
<body>
<header><h1>Portal administration</h1></header>
<main>
  <h2>Sign in</h2>
  <?php if ($error): ?><p class="error"><?= htmlspecialchars($error) ?></p><?php endif; ?>
  <form method="post">
    <p><input type="text" name="username" placeholder="Username" autofocus></p>
    <p><input type="password" name="password" placeholder="Password"></p>
    <p><button type="submit">Sign in</button></p>
  </form>
</main>
</body>
</html>
