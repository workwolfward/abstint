// && 短路：10 / x 只在 x != 0 成立后才求值，所以不会除零。
int main(int x) {
  if (x != 0 && 10 / x > 1) {   //@ expect: safe
    return 1;
  }
  return 0;
}
